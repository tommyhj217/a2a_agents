"""통합 테스트: 실제 OS 프로세스 + TCP 포트로 에이전트들을 띄워서 검증.

  python -m pytest -m integration -s
"""

import os

import pytest

from a2a_lab.launcher import start_all, stop_all
from a2a_lab.orchestrator.probe import probe
from a2a_lab.orchestrator.service import Orchestrator

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def processes():
    os.environ["LLM_PROVIDER"] = os.environ.get("TEST_LLM_PROVIDER", "mock")
    procs = start_all(orchestrator=True, quiet=True)
    yield
    stop_all(procs)


async def test_real_network_orchestration(processes):
    o = await Orchestrator().start()
    try:
        assert len(o.registry.agents) == 5
        res = await o.run("A2A 소개 글을 작성하고 일본어로 번역해줘")
        assert res["status"] == "completed", res
        assert res["final_data"]["target_lang"] == "ja"
    finally:
        await o.close()


@pytest.mark.parametrize("port", [9101, 9102, 9103, 9105])
async def test_probe_each_agent(processes, port):
    rep = await probe(f"http://127.0.0.1:{port}")
    print(rep.render())
    assert rep.verdict in ("USABLE", "USABLE_WITH_WARNINGS")


async def test_probe_orchestrator_as_agent(processes):
    rep = await probe("http://127.0.0.1:9100/a2a", sample_input="(2+3)*4 계산")
    assert rep.verdict != "NOT_USABLE", rep.render()
    assert "20" in rep.sample_output
