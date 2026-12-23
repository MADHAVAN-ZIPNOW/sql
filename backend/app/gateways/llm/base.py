"""LLM gateway contract. Services depend on this protocol, never on a vendor SDK."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    stop_reason: str | None = None


class LLMError(Exception):
    """Base class. Messages are safe to log but are never shown to API clients."""
    code = "LLM_ERROR"


class LLMNotConfigured(LLMError):
    code = "NOT_CONFIGURED"


class LLMBusy(LLMError):  # provider rate limit / overload
    code = "BUSY"


class LLMTimeout(LLMError):
    code = "TIMEOUT"


class LLMFailed(LLMError):
    code = "FAILED"


class LLMClient(Protocol):
    async def complete(self, *, system: str, messages: list[dict[str, str]], max_tokens: int) -> LLMResult: ...
