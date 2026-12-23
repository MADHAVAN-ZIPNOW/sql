"""LLM gateway backed by a Claude *subscription* token through the Claude Agent SDK.

DEVELOPMENT / PERSONAL TESTING ONLY. A subscription login is for personal use of Claude tools; serving other users'
requests through it is not allowed by Anthropic's terms, and rate limits follow the plan. Production refuses this
provider (see Settings). Use ANTHROPIC_API_KEY for anything real.

The SDK drives the Claude Code CLI, so tools are all disabled and the run is one turn: the model can only answer text.
"""
from __future__ import annotations

import asyncio
import logging

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKError, CLINotFoundError, ResultMessage,
                              TextBlock, query)

from app.gateways.llm.base import LLMBusy, LLMFailed, LLMNotConfigured, LLMResult, LLMTimeout

log = logging.getLogger("app.llm")


def _flatten(messages: list[dict[str, str]]) -> str:
    """The SDK takes one prompt string; keep roles so earlier turns stay distinguishable."""
    if len(messages) == 1:
        return messages[0]["content"]
    return "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)


class SubscriptionClient:
    def __init__(self, token: str, model: str, timeout: float):
        self.model = model
        self._token = token
        self._timeout = timeout

    async def _run(self, system: str, prompt: str) -> tuple[str, ResultMessage | None]:
        options = ClaudeAgentOptions(
            system_prompt=system, model=self.model, max_turns=1, tools=[], allowed_tools=[], setting_sources=[],
            # Subscription auth only: blank the API key so this path can never bill an API account.
            env={"CLAUDE_CODE_OAUTH_TOKEN": self._token, "ANTHROPIC_API_KEY": ""},
        )
        text, result = "", None
        async for msg in query(prompt=prompt, options=options):
            if isinstance(msg, AssistantMessage):
                text += "".join(b.text for b in msg.content if isinstance(b, TextBlock))
            elif isinstance(msg, ResultMessage):
                result = msg
        return text, result

    async def complete(self, *, system: str, messages: list[dict[str, str]], max_tokens: int) -> LLMResult:
        # max_tokens cannot be set through the SDK; the prompt builder's own limits and the timeout bound the output.
        try:
            text, result = await asyncio.wait_for(self._run(system, _flatten(messages)), self._timeout)
        except asyncio.TimeoutError as e:
            raise LLMTimeout("timed out") from e
        except CLINotFoundError as e:
            log.error("Claude Code CLI not found; install it (npm i -g @anthropic-ai/claude-code)")
            raise LLMNotConfigured("claude CLI missing") from e
        except ClaudeSDKError as e:
            log.error("Claude SDK call failed: %s", type(e).__name__)
            raise LLMFailed("sdk error") from e
        if result is None or result.is_error:
            status = result.api_error_status if result else None
            if status == 401:
                log.error("Claude rejected the subscription token (expired or revoked?)")
                raise LLMNotConfigured("token rejected")
            if status in (429, 500, 502, 503, 529):
                raise LLMBusy(f"provider status {status}")
            log.error("Claude run failed subtype=%s status=%s", result.subtype if result else None, status)
            raise LLMFailed("run failed")
        usage = result.usage or {}
        return LLMResult(text=text or (result.result or ""), input_tokens=int(usage.get("input_tokens", 0)),
                         output_tokens=int(usage.get("output_tokens", 0)), model=self.model,
                         stop_reason=result.stop_reason)
