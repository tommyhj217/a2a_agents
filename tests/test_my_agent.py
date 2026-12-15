"""5단계: 사용자가 만든 에이전트(templates/my_agent.py)를 붙여서 쓰기."""

import importlib
import importlib.util
from pathlib import Path

import httpx

from a2a_lab.agents import AGENT_MODULES
from a2a_lab.config import DEFAULT_AGENT_PORTS, get_settings
from a2a_lab.orchestrator.client import RemoteAgent
from a2a_lab.orchestrator.engine import Plan, Step
from a2a_lab.orchestrator.probe import probe
from a2a_lab.orchestrator.service import Orchestrator
from a2a_lab.testing import MultiASGITransport

MY = "http://127.0.0.1:9106"


def _template():
    path = Path(__file__).resolve().parent.parent / "templates" / "my_agent.py"
    spec = importlib.util.spec_from_file_location("my_agent_template", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _network(extra: dict | None = None):
    apps = {f"127.0.0.1:{p}": importlib.import_module(AGENT_MODULES[n]).create_app(p) for n, p in DEFAULT_AGENT_PORTS.items()}
    apps["127.0.0.1:9106"] = _template().create_app(9106)
    apps.update(extra or {})
    urls = [f"http://127.0.0.1:{p}" for p in DEFAULT_AGENT_PORTS.values()]
    return MultiASGITransport(apps), urls


async def test_template_agent_is_usable_and_multi_turn():
    tr, _ = _network()
    async with httpx.AsyncClient(transport=tr, timeout=60) as http:
        rep = await probe(MY, http=http)
        assert rep.verdict in ("USABLE", "USABLE_WITH_WARNINGS"), rep.render()
        a = await RemoteAgent.connect(MY, http=http)
        r = await a.send("", {"text": "hello a2a", "upper": True})
        assert r.ok and r.data["echo"] == "HELLO A2A" and r.data["words"] == 2
        q = await a.send("?")
        assert q.needs_input
        r2 = await a.send("이어서 보낸 문장", task_id=q.task_id, context_id=q.context_id)
        assert r2.ok and r2.task_id == q.task_id


async def test_attach_to_running_orchestrator_and_use_in_workflow():
    from a2a_lab.orchestrator.api import create_app

    tr, urls = _network()
    agents_http = httpx.AsyncClient(transport=tr, timeout=60)
    app = create_app(urls, http=agents_http)
    async with app.router.lifespan_context(app):
        tr._t["127.0.0.1:9100"] = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=tr, base_url="http://127.0.0.1:9100", timeout=60) as c:
            assert len((await c.get("/api/agents")).json()["agents"]) == 5
            bad = (await c.post("/api/agents/attach", json={"url": "http://127.0.0.1:9999"})).json()
            assert bad["attached"] is False and bad["probe"]["verdict"] == "NOT_USABLE"

            d = (await c.post("/api/agents/attach", json={"url": MY})).json()
            assert d["attached"] and d["key"] == "my_agent", d
            assert len((await c.post("/api/agents/refresh", json={})).json()["discovery"]) == 6  # 재발견 후에도 유지

            r = (await c.post("/api/call", json={"agent": "my_agent", "text": "a b c"})).json()
            assert r["ok"] and r["data"]["words"] == 3

    o = await Orchestrator([*urls, MY], http=agents_http).start()
    plan = Plan(goal="g", steps=[
        Step("a", "my_agent", data={"text": "one two"}),
        Step("s", "calculator", data={"numbers": ["{{steps.a.data.words}}", "{{steps.a.data.chars}}"]}, depends_on=["a"]),
    ])
    res = await o.engine.run(plan)
    assert res.status == "completed" and res.to_dict()["steps"]["s"]["result"]["data"]["sum"] == 9
    await agents_http.aclose()


def test_extra_agent_urls(monkeypatch):
    monkeypatch.setenv("A2A_EXTRA_AGENT_URLS", "http://127.0.0.1:9106/, http://10.0.0.5:8000")
    urls = get_settings().agent_urls
    assert urls[:5] == [f"http://127.0.0.1:{p}" for p in DEFAULT_AGENT_PORTS.values()]
    assert urls[5:] == ["http://127.0.0.1:9106", "http://10.0.0.5:8000"]
