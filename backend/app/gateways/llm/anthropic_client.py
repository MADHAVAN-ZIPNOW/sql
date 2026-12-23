"""Claude implementation of the LLM gateway."""
from __future__ import annotations

import logging
from functools import lru_cache

import anthropic

from app.core.config import get_settings
from app.gateways.llm.base import LLMBusy, LLMClient, LLMFailed, LLMNotConfigured, LLMResult, LLMTimeout

log = logging.getLogger("app.llm")


class AnthropicClient:
    def __init__(self, api_key: str, model: str, timeout: float):
        self.model = model
        self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=2)

    async def complete(self, *, system: str, messages: list[dict[str, str]], max_tokens: int) -> LLMResult:
        try:
            resp = await self._client.messages.create(model=self.model, max_tokens=max_tokens, system=system,
                                                      messages=messages)  # type: ignore[arg-type]
        except anthropic.AuthenticationError as e:
            log.error("Anthropic rejected the API key")  # operator problem; never surfaced to clients
            raise LLMNotConfigured("API key rejected") from e
        except anthropic.APITimeoutError as e:
            raise LLMTimeout("timed out") from e
        except anthropic.RateLimitError as e:
            raise LLMBusy("provider rate limit") from e
        except anthropic.APIStatusError as e:
            if e.status_code in (429, 500, 502, 503, 529):
                raise LLMBusy(f"provider status {e.status_code}") from e
            log.error("Anthropic request failed status=%s", e.status_code)
            raise LLMFailed(f"provider status {e.status_code}") from e
        except anthropic.APIConnectionError as e:
            raise LLMBusy("connection error") from e
        text = "".join(b.text for b in resp.content if b.type == "text")
        return LLMResult(text=text, input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens,
                         model=resp.model, stop_reason=resp.stop_reason)


@lru_cache
def get_llm_client() -> LLMClient:
    s = get_settings()
    if s.llm_provider == "claude_subscription":
        if not s.claude_code_oauth_token:
            raise LLMNotConfigured("CLAUDE_CODE_OAUTH_TOKEN is not set")
        from app.gateways.llm.subscription_client import SubscriptionClient  # lazy: dev-only dependency
        return SubscriptionClient(s.claude_code_oauth_token, s.ai_model, s.ai_timeout_seconds)
    if not s.anthropic_api_key:
        raise LLMNotConfigured("ANTHROPIC_API_KEY is not set")
    return AnthropicClient(s.anthropic_api_key, s.ai_model, s.ai_timeout_seconds)
