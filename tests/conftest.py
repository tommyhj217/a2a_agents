import os
os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

os.environ["LLM_PROVIDER"] = os.environ.get("TEST_LLM_PROVIDER", "mock")
os.environ.setdefault("MOCK_LATENCY_MS", "50")
os.environ.pop("A2A_API_KEY", None)
os.environ.pop("A2A_AGENT_URLS", None)

import pytest  # noqa: E402

from a2a_lab import llm  # noqa: E402
from a2a_lab.orchestrator.service import Orchestrator  # noqa: E402
from a2a_lab.testing import in_process_agents  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_llm():
    llm._cached = None
    yield
    llm._cached = None


@pytest.fixture
async def orch():
    http, urls = in_process_agents()
    o = await Orchestrator(urls, http=http).start()
    yield o
    await o.close()
    await http.aclose()
