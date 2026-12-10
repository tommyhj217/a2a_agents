"""4단계: 서비스화 관련 — 인증, 오케스트레이터 REST API, 오케스트레이터의 A2A 노출(계층형)."""

import asyncio

import httpx

from a2a_lab.orchestrator.client import RemoteAgent
from a2a_lab.orchestrator.probe import probe
from a2a_lab.testing import MultiASGITransport, in_process_agents


async def test_api_key_required(monkeypatch):
    monkeypatch.setenv("A2A_API_KEY", "s3cret")
    http, urls = in_process_agents(["calculator"])  # 키 없는 클라이언트
    card = (await http.get(urls[0] + "/.well-known/agent-card.json")).json()
    assert "apiKey" in card["securitySchemes"]  # 카드는 공개 + 인증 방식 광고
    r = await http.post(urls[0] + "/", json={"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {}})
    assert r.status_code == 401
    rep = await probe(urls[0], http=http)
    st = {c.id: c.status for c in rep.checks}
    assert st["C5"] == "FAIL" and rep.verdict == "NOT_USABLE"
    await http.aclose()

    http2, _ = in_process_agents(["calculator"], headers={"X-API-Key": "s3cret"})
    a = await RemoteAgent.connect(urls[0], http=http2)
    res = await a.send("6*7")
    assert res.ok and res.data["value"] == 42
    await http2.aclose()


async def test_orchestrator_rest_api_and_a2a_mount():
    from a2a_lab.orchestrator.api import create_app

    agents_http, urls = in_process_agents()
    app = create_app(urls, http=agents_http)
    async with app.router.lifespan_context(app):
        tr = MultiASGITransport({"127.0.0.1:9100": app})
        async with httpx.AsyncClient(transport=tr, base_url="http://127.0.0.1:9100", timeout=30) as c:
            ag = (await c.get("/api/agents")).json()
            assert len(ag["agents"]) == 5 and ag["llm"] == "mock"

            r = (await c.post("/api/call", json={"agent": "calculator", "text": "2+2"})).json()
            assert r["ok"] and r["data"]["value"] == 4

            plan = (await c.post("/api/plan", json={"goal": "(1+2)*3 계산", "mode": "auto"})).json()
            assert plan["steps"][0]["agent"] == "calculator"

            rid = (await c.post("/api/runs", json={"goal": "A2A 소개", "mode": "sequential"})).json()["run_id"]
            for _ in range(100):
                st = (await c.get(f"/api/runs/{rid}")).json()
                if st["status"] != "running":
                    break
                await asyncio.sleep(0.05)
            assert st["status"] == "completed" and st["result"]["final_text"]

            # 오케스트레이터 자체를 A2A 에이전트로 호출 (계층형 오케스트레이션)
            orch_agent = await RemoteAgent.connect("http://127.0.0.1:9100/a2a", http=c)
            assert orch_agent.name == "Orchestrator Agent"
            res = await orch_agent.send("(10+5)*2 계산해줘")
            assert res.ok and "30" in res.text, res
            assert any("step_finished" in p for p in res.progress)
    await agents_http.aclose()
