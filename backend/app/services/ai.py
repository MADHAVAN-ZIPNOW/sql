"""AI assistant: schema-aware NL->SQL, explain, optimize and fix. Generates text only; nothing here executes SQL."""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.gateways.llm.base import LLMBusy, LLMClient, LLMError, LLMNotConfigured, LLMTimeout
from app.models.identity import User
from app.repositories.content import AIChatRepository
from app.repositories.tenancy import ConnectionRepository
from app.schemas.ai import AIResultOut, ChatMessageOut, ContextOut, HistoryTurn, UsageOut
from app.services import ai_context, ai_prompts
from app.services.audit import AuditService
from app.services.billing import BillingService
from app.services.schema import SchemaService
from app.services.sql_check import check_sql

log = logging.getLogger("app.ai")


class AIUnavailable(AppError):
    status_code, code = 503, "AI_UNAVAILABLE"


class AIBadResponse(AppError):
    status_code, code = 502, "AI_BAD_RESPONSE"


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


def parse_model_output(text: str) -> dict[str, Any]:
    """The model is told to return one JSON object; tolerate fences or stray prose around it, nothing more."""
    t = _FENCE.sub("", text.strip())
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end <= start:
        raise AIBadResponse("The AI returned an unreadable response. Please try again.")
    try:
        obj = json.loads(t[start:end + 1])
    except json.JSONDecodeError as e:
        raise AIBadResponse("The AI returned an unreadable response. Please try again.") from e
    if not isinstance(obj, dict):
        raise AIBadResponse("The AI returned an unreadable response. Please try again.")
    return obj


def _strs(v: Any) -> list[str]:
    return [str(x).strip()[:500] for x in v if str(x).strip()][:20] if isinstance(v, list) else []


class AIService:
    def __init__(self, db: AsyncSession, audit: AuditService, schemas: SchemaService, llm: LLMClient | None, llm_error: LLMError | None = None):
        self.db, self.audit, self.schemas, self.llm, self._llm_error = db, audit, schemas, llm, llm_error
        self.conns = ConnectionRepository(db)
        self.chat = AIChatRepository(db)
        self.settings = get_settings()

    async def generate(self, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID, question: str,
                       history: list[HistoryTurn]) -> AIResultOut:
        hist = [h.model_dump() for h in history]
        # earlier user turns count toward relevance so follow-ups ("and by month?") keep their tables
        topic = " ".join([h["content"] for h in hist if h["role"] == "user"] + [question])
        return await self._run("generate", org_id, actor, conn_id, topic, question=question, history=hist)

    async def explain(self, org_id, actor, conn_id, sql: str) -> AIResultOut:
        return await self._run("explain", org_id, actor, conn_id, sql, sql=sql)

    async def optimize(self, org_id, actor, conn_id, sql: str) -> AIResultOut:
        return await self._run("optimize", org_id, actor, conn_id, sql, sql=sql)

    async def fix(self, org_id, actor, conn_id, sql: str, error: str) -> AIResultOut:
        return await self._run("fix", org_id, actor, conn_id, f"{sql} {error}", sql=sql, error=error)

    async def _run(self, task: str, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID, topic: str, **inputs: Any) -> AIResultOut:
        conn = await self.conns.get(org_id, conn_id)  # tenant check first: other orgs' ids are 404
        if conn is None:
            raise NotFound("Connection not found")
        if self.llm is None:
            raise AIUnavailable("The AI assistant is not configured on this server.", {"reason": "not_configured"})
        snap = (await self.schemas.get(org_id, conn_id)).schema_json
        ctx = ai_context.build_context(snap, topic, self.settings.ai_max_context_tables)
        if not ctx.included:
            raise AIUnavailable("The database has no tables to query.", {"reason": "empty_schema"})
        await BillingService(self.db).enforce(org_id, "ai_request")
        system = ai_prompts.system_prompt(task, snap["engine"], conn.max_rows)
        messages = ai_prompts.build_messages(task, ctx.text, **inputs)
        try:
            res = await self.llm.complete(system=system, messages=messages, max_tokens=self.settings.ai_max_output_tokens)
        except LLMError as e:
            await self._fail(task, actor, org_id, conn_id, e.code)
            if isinstance(e, LLMNotConfigured):
                raise AIUnavailable("The AI assistant is not configured on this server.", {"reason": "not_configured"}) from e
            if isinstance(e, (LLMBusy, LLMTimeout)):
                raise AIUnavailable("The AI service is busy or slow right now. Please retry shortly.", {"reason": e.code.lower()}) from e
            raise AIUnavailable("The AI service failed. Please try again.", {"reason": "failed"}) from e
        try:
            obj = parse_model_output(res.text)
        except AIBadResponse:
            await self._fail(task, actor, org_id, conn_id, "BAD_RESPONSE")
            raise
        billing = BillingService(self.db)  # a successful model answer is billable; failures above are not
        billing.record(org_id, actor.id, "ai_request")
        billing.record(org_id, actor.id, "ai_tokens", res.input_tokens + res.output_tokens)
        sql = obj.get("sql") if isinstance(obj.get("sql"), str) and obj["sql"].strip() else None
        sql = sql.strip().rstrip(";").strip() if sql else None
        warnings: list[str] = []
        used = _strs(obj.get("tables_used"))
        read_only = False
        if sql:
            known = {(s["name"], t["name"]) for s in snap["schemas"] for t in s["tables"]}
            default = snap.get("database") if snap["engine"] == "mysql" else "dbo" if snap["engine"] == "mssql" else "public"
            chk = check_sql(sql, snap["engine"], known, default)
            read_only, warnings, used = chk.read_only, chk.warnings, chk.tables or used
        if res.stop_reason == "max_tokens":
            warnings.append("The answer was cut off because it was too long; the SQL may be incomplete.")
        if ctx.narrowed:
            warnings.append(f"The schema is large; only {len(ctx.included)} of {ctx.total} tables were considered.")
        await self.audit.log(f"ai.{task}", actor_id=actor.id, org_id=org_id, resource_type="connection", resource_id=conn_id,
                             meta={"model": res.model, "input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
                                   "tables_in_prompt": len(ctx.included), "has_sql": sql is not None})
        out = AIResultOut(
            connection_id=conn_id, task=task, sql=sql, explanation=str(obj.get("explanation") or "").strip()[:4000],
            assumptions=_strs(obj.get("assumptions")), suggestions=_strs(obj.get("suggestions")), tables_used=used,
            is_read_only=read_only, warnings=warnings,
            usage=UsageOut(model=res.model, input_tokens=res.input_tokens, output_tokens=res.output_tokens),
            context=ContextOut(tables_in_prompt=len(ctx.included), total_tables=ctx.total, narrowed=ctx.narrowed))
        self._remember(task, org_id, actor, conn_id, inputs.get("question"), out)
        return out

    def _remember(self, task: str, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID, question: str | None, out: AIResultOut) -> None:
        """Persist the exchange (question + structured answer, never any query result data) so the chat survives page changes."""
        now = datetime.now(timezone.utc)  # explicit timestamps keep the question strictly before its answer
        base = dict(organization_id=org_id, user_id=actor.id, connection_id=conn_id, task=task)
        if question:
            self.chat.add(**base, role="user", content=question, created_at=now)
        self.chat.add(**base, role="assistant", content=out.explanation or (out.sql or ""), question=question,
                      result=out.model_dump(mode="json"), created_at=datetime.now(timezone.utc))

    async def get_chat(self, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID) -> list[ChatMessageOut]:
        rows = await self.chat.list(org_id, actor.id, conn_id)
        return [ChatMessageOut.model_validate(r) for r in rows]

    async def clear_chat(self, org_id: uuid.UUID, actor: User, conn_id: uuid.UUID) -> None:
        await self.chat.clear(org_id, actor.id, conn_id)

    async def _fail(self, task: str, actor: User, org_id: uuid.UUID, conn_id: uuid.UUID, code: str) -> None:
        await self.audit.log("ai.failed", actor_id=actor.id, org_id=org_id, resource_type="connection", resource_id=conn_id,
                             meta={"task": task, "error": code})
        await self.db.commit()  # keep the audit row; the request is about to fail and roll back
