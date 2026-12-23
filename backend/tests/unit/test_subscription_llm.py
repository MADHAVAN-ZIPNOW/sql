"""The Agent SDK is faked: no token is available here, so the real subscription path is NOT exercised by these tests."""
import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from app.gateways.llm import subscription_client as sc
from app.gateways.llm.base import LLMBusy, LLMNotConfigured, LLMTimeout


def result(**kw):
    base = dict(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s",
                usage={"input_tokens": 11, "output_tokens": 7}, result="ignored")
    return ResultMessage(**{**base, **kw})


def fake(msgs, seen=None):
    async def q(*, prompt, options):
        if seen is not None:
            seen.update(prompt=prompt, options=options)
        for m in msgs:
            yield m
    return q


@pytest.fixture
def client():
    return sc.SubscriptionClient("tok", "claude-sonnet-5-5", 5)


async def test_returns_text_and_usage_and_locks_down_the_run(client, monkeypatch):
    seen = {}
    msg = AssistantMessage(content=[TextBlock(text="SELECT 1")], model="m")
    monkeypatch.setattr(sc, "query", fake([msg, result()], seen))
    r = await client.complete(system="sys", messages=[{"role": "user", "content": "q"}], max_tokens=100)
    assert (r.text, r.input_tokens, r.output_tokens) == ("SELECT 1", 11, 7)
    o = seen["options"]
    assert o.tools == [] and o.max_turns == 1 and o.system_prompt == "sys"
    assert o.env["ANTHROPIC_API_KEY"] == "" and o.env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok"  # cannot bill an API account
    assert seen["prompt"] == "q"


async def test_multi_turn_keeps_roles(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(sc, "query", fake([result()], seen))
    await client.complete(system="s", messages=[{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                                                {"role": "user", "content": "c"}], max_tokens=1)
    assert "[assistant]\nb" in seen["prompt"]


@pytest.mark.parametrize("status,exc", [(401, LLMNotConfigured), (429, LLMBusy), (529, LLMBusy)])
async def test_error_results_map_to_gateway_errors(client, monkeypatch, status, exc):
    monkeypatch.setattr(sc, "query", fake([result(is_error=True, api_error_status=status)]))
    with pytest.raises(exc):
        await client.complete(system="s", messages=[{"role": "user", "content": "q"}], max_tokens=1)


async def test_timeout(monkeypatch):
    import asyncio

    async def slow(*, prompt, options):
        await asyncio.sleep(5)
        yield result()
    monkeypatch.setattr(sc, "query", slow)
    with pytest.raises(LLMTimeout):
        await sc.SubscriptionClient("t", "m", 0.05).complete(system="s", messages=[{"role": "user", "content": "q"}], max_tokens=1)
