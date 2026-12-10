"""3단계: 원격 에이전트 사용 가능 여부 판별."""

from a2a_lab.orchestrator.probe import probe
from a2a_lab.testing import in_process_agents


async def test_probe_usable_agent():
    http, urls = in_process_agents(["calculator"])
    rep = await probe(urls[0], http=http)
    st = {c.id: c.status for c in rep.checks}
    assert st["C1"] == st["C2"] == st["C3"] == st["C6"] == st["C7"] == st["C8"] == st["C9"] == "PASS"
    assert st["C5"] == "WARN"  # 인증 없음 경고
    assert rep.verdict == "USABLE_WITH_WARNINGS"
    print(rep.render())
    await http.aclose()


async def test_probe_dead_agent():
    http, _ = in_process_agents(["calculator"])
    rep = await probe("http://127.0.0.1:9999", http=http)
    assert rep.verdict == "NOT_USABLE" and rep.checks[0].status == "FAIL"
    await http.aclose()


async def test_probe_multi_turn_agent_warns():
    http, urls = in_process_agents(["translator"])
    rep = await probe(urls[0], http=http, sample_input="안녕하세요")
    assert {c.id: c.status for c in rep.checks}["C6"] == "WARN"
    await http.aclose()
