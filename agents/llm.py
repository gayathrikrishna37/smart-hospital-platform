"""Azure OpenAI client (Foundry) with token accounting, budgets, retries and telemetry.
Returns None when the model is not configured or fails, so every agent has a deterministic fallback."""
import json
import time

from common import config
from common.logging import log
from common.telemetry import metrics, span

ENDPOINT = config.env("AOAI_ENDPOINT")
KEY = config.env("AOAI_API_KEY")
CHAT = config.env("CHAT_DEPLOYMENT", "chat")
EMBED = config.env("EMBED_DEPLOYMENT", "embed")
API_VERSION = config.env("AOAI_API_VERSION", "2024-10-21")
MAX_TOKENS = int(config.env("MAX_TOKENS_PER_REQUEST", "700"))
DAILY_BUDGET = int(config.env("DAILY_TOKEN_BUDGET", "200000"))

_client = None
_usage = {"day": time.strftime("%Y-%m-%d"), "by_agent": {}}


def enabled() -> bool:
    return bool(ENDPOINT and KEY)


def client():
    global _client
    if _client is None and enabled():
        from openai import AzureOpenAI
        _client = AzureOpenAI(azure_endpoint=ENDPOINT, api_key=KEY, api_version=API_VERSION, max_retries=2, timeout=20)
    return _client


def _budget_ok(agent: str) -> bool:
    today = time.strftime("%Y-%m-%d")
    if _usage["day"] != today:
        _usage.update(day=today, by_agent={})
    return _usage["by_agent"].get(agent, 0) < DAILY_BUDGET


def chat(agent: str, system: str, user: str, json_mode: bool = False, temperature: float = 0.1) -> str | None:
    if not enabled():
        return None
    if not _budget_ok(agent):
        metrics.inc("sh.llm.errors", code="budget")
        log("llm.budget_exceeded", "WARNING", error_code="LLM_BUDGET", agent=agent)
        return None
    t0 = time.perf_counter()
    with span("llm.call", deployment=CHAT, agent=agent) as sp:
        try:
            kw = {"response_format": {"type": "json_object"}} if json_mode else {}
            r = client().chat.completions.create(model=CHAT, temperature=temperature, max_tokens=MAX_TOKENS,
                                                 messages=[{"role": "system", "content": system},
                                                           {"role": "user", "content": user}], **kw)
            u = r.usage
            if u:
                metrics.inc("sh.llm.tokens", u.prompt_tokens, deployment=CHAT, kind="prompt", agent=agent)
                metrics.inc("sh.llm.tokens", u.completion_tokens, deployment=CHAT, kind="completion", agent=agent)
                _usage["by_agent"][agent] = _usage["by_agent"].get(agent, 0) + u.total_tokens
                if sp is not None:
                    sp.set_attribute("tokens_in", u.prompt_tokens)
                    sp.set_attribute("tokens_out", u.completion_tokens)
            metrics.observe("sh.llm.latency_ms", (time.perf_counter() - t0) * 1000, deployment=CHAT)
            metrics.inc("sh.llm.calls", deployment=CHAT, status="ok")
            return r.choices[0].message.content
        except Exception as e:
            name = type(e).__name__
            code = "429" if "RateLimit" in name else ("timeout" if "Timeout" in name else
                                                      ("filter" if "content_filter" in str(e) else name[:20]))
            metrics.inc("sh.llm.errors", code=code)
            metrics.inc("sh.llm.calls", deployment=CHAT, status="error")
            log("llm.error", "ERROR", error_code="LLM_RATE_LIMIT" if code == "429" else "LLM_ERROR", agent=agent, exception=name)
            return None


def chat_json(agent: str, system: str, user: str) -> dict | None:
    out = chat(agent, system + "\nRespond with a single JSON object only.", user, json_mode=True)
    if not out:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def embed(texts: list[str]) -> list[list[float]] | None:
    if not enabled():
        return None
    try:
        with span("llm.embed", deployment=EMBED):
            r = client().embeddings.create(model=EMBED, input=texts)
            metrics.inc("sh.llm.tokens", r.usage.total_tokens, deployment=EMBED, kind="embedding", agent="rag")
            return [d.embedding for d in r.data]
    except Exception as e:
        metrics.inc("sh.llm.errors", code=type(e).__name__[:20])
        return None
