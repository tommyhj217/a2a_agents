"""1단계: 개별 에이전트를 A2A 클라이언트로 직접 호출 (발견 → 실행 → 결과수집)."""

from a2a_lab.orchestrator.client import RemoteAgent
from a2a_lab.testing import in_process_agents


async def test_discovery_reads_cards(orch):
    assert set(orch.registry.agents) == {"researcher", "writer", "reviewer", "translator", "calculator"}
    assert all(s.ok for s in orch.registry.status)
    calc = orch.registry.get("calculator")
    assert {s["id"] for s in calc.skills()} == {"calculate", "stats"}
    assert calc.streaming


async def test_calculator_text_and_data(orch):
    r = await orch.registry.get("calculator").send("(3+4)*12")
    assert r.ok and r.data["value"] == 84
    assert "84" in r.text
    assert r.task_id and r.context_id
    assert any("작업 시작" in p for p in r.progress)  # 스트리밍 진행 메시지 수신


async def test_calculator_stats_datapart(orch):
    r = await orch.registry.get("calculator").send("", {"numbers": [1, 2, 3, 4]})
    assert r.ok and r.data["mean"] == 2.5 and r.data["count"] == 4


async def test_invalid_input_is_rejected_not_crash(orch):
    r = await orch.registry.get("calculator").send("__import__('os')")
    assert r.state == "rejected" and "입력 오류" in r.error


async def test_reviewer_returns_structured_data(orch):
    r = await orch.registry.get("reviewer").send("", {"draft": "# 제목\n초안 본문"})
    assert r.ok
    assert set(r.data) >= {"score", "approved", "feedback"}


async def test_non_streaming_client_gets_same_result():
    http, urls = in_process_agents(["calculator"])
    a = await RemoteAgent.connect(urls[0], http=http, streaming=False)
    r = await a.send("2**10")
    assert r.ok and r.data["value"] == 1024 and r.event_count == 1
    await http.aclose()


async def test_multi_turn_input_required(orch):
    tr = orch.registry.get("translator")
    first = await tr.send("안녕하세요, 만나서 반갑습니다")
    assert first.state == "input-required" and "언어" in first.question
    second = await tr.send("en", task_id=first.task_id, context_id=first.context_id)
    assert second.ok and second.task_id == first.task_id
    assert second.data["target_lang"] == "en"
    assert "안녕하세요" in second.text  # mock 번역은 원문을 포함


async def test_get_task_after_completion(orch):
    calc = orch.registry.get("calculator")
    r = await calc.send("1+1")
    t = await calc.get_task(r.task_id)
    assert t["status"]["state"] == "TASK_STATE_COMPLETED"
    assert t["artifacts"][0]["parts"][1]["data"]["value"] == 2


async def test_unreachable_agent_reported_not_fatal():
    http, urls = in_process_agents(["calculator"])
    from a2a_lab.orchestrator.registry import AgentRegistry

    reg = AgentRegistry(http=http)
    st = await reg.discover(urls + ["http://127.0.0.1:9999"])
    assert [s.ok for s in st] == [True, False]
    assert "calculator" in reg
    await http.aclose()
