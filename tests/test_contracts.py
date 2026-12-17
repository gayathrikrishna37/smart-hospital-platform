"""Contract tests (consumer-driven, static): every event field and every API route that a consumer
depends on must be provided by its producer. Runs offline in milliseconds: pytest -q tests/test_contracts.py"""
import ast
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.catalog import all_subscriptions  # noqa: E402

SOURCES = {p.parent.name if p.parent.name != "agents" else "agents": p
           for p in [*ROOT.glob("services/*/app.py"), ROOT / "agents" / "app.py"]}
AGENT_FILES = [ROOT / "agents" / f for f in ("app.py", "tools.py", "specialists.py", "orchestrator.py")]


def _str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


# ---------------------------------------------------------------- events
def producers() -> dict[str, list[tuple[str, set]]]:
    """event_type -> [(service, data keys provided)] from kit.publish(s, "Event", {...}, patient_id=...)."""
    out: dict[str, list] = {}
    for svc, path in SOURCES.items():
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "publish" and len(n.args) >= 3 and _str(n.args[1]):
                data = n.args[2]
                keys = {_str(k) for k in data.keys} if isinstance(data, ast.Dict) else {"*"}
                if any(k.arg == "patient_id" for k in n.keywords):
                    keys.add("patient_id")
                out.setdefault(_str(n.args[1]), []).append((svc, keys))
    return out


def consumers() -> dict[str, list[tuple[str, str, set]]]:
    """event_type -> [(service, handler, required keys)]; required = d["key"] reads where d = env["data"]."""
    out: dict[str, list] = {}
    for svc, path in SOURCES.items():
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(fn, ast.FunctionDef):
                continue
            events = [_str(a) for dec in fn.decorator_list if isinstance(dec, ast.Call) and getattr(dec.func, "attr", "") == "on"
                      for a in dec.args if _str(a)]
            if not events:
                continue
            aliases = {"__envdata__"}
            for n in ast.walk(fn):  # d = env["data"]
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Subscript) and _str(n.value.slice) == "data" \
                        and isinstance(n.value.value, ast.Name) and n.value.value.id in ("env", "envelope"):
                    aliases |= {t.id for t in n.targets if isinstance(t, ast.Name)}
            env_name = fn.args.args[1].arg if len(fn.args.args) > 1 else "env"
            req, optional = set(), set()
            for n in ast.walk(fn):
                if isinstance(n, ast.Subscript) and _str(n.slice):
                    base = n.value
                    if (isinstance(base, ast.Name) and base.id in aliases) or (
                            isinstance(base, ast.Subscript) and _str(base.slice) == "data"
                            and isinstance(base.value, ast.Name) and base.value.id == env_name):
                        req.add(_str(n.slice))
                if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "get" and isinstance(n.func.value, ast.Name) \
                        and n.func.value.id in aliases and n.args and _str(n.args[0]):
                    optional.add(_str(n.args[0]))  # d.get("x") guard -> field is optional
            req -= optional
            for e in events:
                out.setdefault(e, []).append((svc, fn.name, req))
    return out


PRODUCERS, CONSUMERS, SUBS = producers(), consumers(), all_subscriptions()


def test_every_subscribed_event_has_a_producer():
    missing = sorted({e for evs in SUBS.values() for e in evs} - set(PRODUCERS))
    assert not missing, f"subscribed but never published: {missing}"


def test_every_subscription_has_a_handler():
    gaps = [(svc, e) for svc, evs in SUBS.items() for e in evs
            if not any(c[0] == svc for c in CONSUMERS.get(e, []))]
    assert not gaps, f"subscribed without a handler: {gaps}"


def test_every_handler_is_subscribed():
    gaps = [(c[0], e) for e, cs in CONSUMERS.items() for c in cs if e not in SUBS.get(c[0], [])]
    assert not gaps, f"handler with no subscription (events would never arrive): {gaps}"


CASES = [(e, svc, h, req) for e, cs in CONSUMERS.items() for svc, h, req in cs]


@pytest.mark.parametrize("event,consumer,handler,required", CASES, ids=[f"{c[1]}:{c[0]}" for c in CASES])
def test_event_fields_consumers_need_are_published(event, consumer, handler, required):
    for producer, provided in PRODUCERS.get(event, []):
        if "*" in provided:
            continue
        missing = required - provided
        assert not missing, f"{producer} publishes {event} without {sorted(missing)} needed by {consumer}.{handler}"


# ---------------------------------------------------------------- APIs
def routes() -> dict[str, set[tuple[str, str]]]:
    """service -> {(METHOD, regex)} for every /v1 route it serves."""
    out: dict[str, set] = {}
    for svc, path in SOURCES.items():
        for m in re.finditer(r'@(?:r|kit\.router)\.(get|post|put|delete)\("([^"]+)"', path.read_text(encoding="utf-8")):
            rx = "^/v1" + re.sub(r"\{[^}]+\}", "[^/]+", m.group(2)) + "$"
            out.setdefault(svc, set()).add((m.group(1).upper(), rx))
    return out


def calls() -> list[tuple[str, str, str, str]]:
    """(caller file, target service, METHOD, path) for http.call(...) and ctx.api(...)."""
    out = []
    files = [*SOURCES.values(), *AGENT_FILES]
    pat = re.compile(r'(?:http\.call|ctx\.api)\(\s*"([a-z_]+)",\s*"([A-Z]+)",\s*f?"([^"]+)"')
    for f in set(files):
        for m in pat.finditer(f.read_text(encoding="utf-8")):
            out.append((f"{f.parent.name}/{f.name}", m.group(1), m.group(2), re.sub(r"\{[^}]+\}", "X", m.group(3).split("?")[0])))
    return out


ROUTES, CALLS = routes(), calls()


@pytest.mark.parametrize("caller,service,method,path", CALLS, ids=[f"{c[1]} {c[2]} {c[3]}" for c in CALLS])
def test_called_api_exists_on_provider(caller, service, method, path):
    assert service in ROUTES, f"{caller} calls unknown service {service}"
    assert any(m == method and re.match(rx, path) for m, rx in ROUTES[service]), \
        f"{caller} calls {method} {service}{path}, which the provider does not serve"


def test_contract_scan_found_something():
    assert len(PRODUCERS) >= 15 and len(CASES) >= 20 and len(CALLS) >= 20
