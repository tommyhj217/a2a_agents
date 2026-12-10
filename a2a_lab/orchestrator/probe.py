"""에이전트 사용 가능 여부 판별기 (A2A Conformance / Usability Probe).

"원격에서 실행 중인 이 에이전트를 우리 오케스트레이터가 가져다 쓸 수 있는가?" 를
단계별 체크리스트로 판정한다.

  C1 카드 발견        : /.well-known/agent-card.json 응답 + 파싱
  C2 카드 필수 필드    : name/description/version/supported_interfaces/skills
  C3 바인딩 호환       : JSONRPC 또는 HTTP+JSON, protocol_version 1.x(또는 0.3 호환)
  C4 광고 URL 일치     : 카드가 광고하는 URL 이 우리가 접근한 주소와 일치/접근 가능한지
  C5 인증 요구사항     : security scheme 선언 여부와 우리가 자격증명을 갖고 있는지
  C6 실제 호출         : 스킬 예시(또는 지정 입력)로 SendMessage → 제한시간 내 terminal 상태
  C7 결과 추출         : 아티팩트/메시지에서 text 또는 data 를 꺼낼 수 있는지
  C8 스트리밍          : capabilities.streaming=true 면 SSE 이벤트가 실제로 여러 개 오는지
  C9 작업 조회         : GetTask(task_id) 로 결과를 다시 가져올 수 있는지 (비동기/폴링 패턴)
  C10 오류 처리        : 잘못된 입력에 서버가 죽지 않고 A2A 상태/에러로 응답하는지

판정: USABLE / USABLE_WITH_WARNINGS / NOT_USABLE
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from urllib.parse import urlparse

import httpx
from a2a.client import A2ACardResolver

from a2a_lab.orchestrator.client import RemoteAgent, default_http_client

SUPPORTED_BINDINGS = {"JSONRPC", "HTTP+JSON"}


@dataclass
class Check:
    id: str
    title: str
    status: str  # PASS | WARN | FAIL | SKIP
    detail: str = ""


@dataclass
class ProbeReport:
    url: str
    verdict: str = "NOT_USABLE"
    agent_name: str = ""
    checks: list[Check] = field(default_factory=list)
    sample_output: str = ""
    latency_ms: int = 0

    def add(self, cid, title, status, detail=""):
        self.checks.append(Check(cid, title, status, detail))

    def to_dict(self):
        return asdict(self)

    def render(self) -> str:
        icon = {"PASS": "✅", "WARN": "⚠️ ", "FAIL": "❌", "SKIP": "⏭️ "}
        lines = [f"\n== A2A Probe: {self.url}  ({self.agent_name or '?'}) =="]
        for c in self.checks:
            lines.append(f"{icon[c.status]} {c.id:<4} {c.title:<18} {c.detail}")
        lines.append(f"\n판정: {self.verdict}   (호출 지연 {self.latency_ms} ms)")
        if self.sample_output:
            lines.append(f"샘플 출력: {self.sample_output[:200]!r}")
        return "\n".join(lines)


async def probe(
    url: str,
    *,
    sample_input: str | None = None,
    sample_data: dict | None = None,
    api_key: str | None = None,
    http: httpx.AsyncClient | None = None,
    timeout: float = 120.0,
    check_errors: bool = True,
) -> ProbeReport:
    rep = ProbeReport(url=url)
    own = http is None
    http = http or default_http_client(api_key)
    try:
        # C1 ------------------------------------------------------------
        try:
            card = await A2ACardResolver(http, url).get_agent_card()
            rep.agent_name = card.name
            rep.add("C1", "카드 발견", "PASS", "/.well-known/agent-card.json")
        except Exception as e:
            rep.add("C1", "카드 발견", "FAIL", f"{type(e).__name__}: {str(e)[:200]}")
            return _finish(rep)

        # C2 ------------------------------------------------------------
        missing = [f for f in ("name", "description", "version") if not getattr(card, f)]
        if not card.supported_interfaces:
            missing.append("supported_interfaces")
        if not card.skills:
            missing.append("skills")
        rep.add("C2", "카드 필수 필드", "FAIL" if missing else "PASS", f"누락: {missing}" if missing else f"skills={len(card.skills)}")

        # C3 ------------------------------------------------------------
        ifaces = [(i.protocol_binding, i.protocol_version or "?", i.url) for i in card.supported_interfaces]
        usable = [i for i in ifaces if i[0] in SUPPORTED_BINDINGS]
        if not usable:
            rep.add("C3", "바인딩 호환", "FAIL", f"지원 바인딩 없음: {ifaces}")
            return _finish(rep)
        legacy = [i for i in usable if i[1].startswith("0.")]
        rep.add("C3", "바인딩 호환", "WARN" if legacy and len(legacy) == len(usable) else "PASS",
                ", ".join(f"{b}@{v}" for b, v, _ in usable) + (" (0.x 호환모드)" if legacy else ""))

        # C4 ------------------------------------------------------------
        adv = urlparse(usable[0][2])
        req = urlparse(url)
        if adv.hostname in ("127.0.0.1", "localhost", "0.0.0.0") and req.hostname not in ("127.0.0.1", "localhost"):
            rep.add("C4", "광고 URL", "FAIL", f"카드가 {usable[0][2]} 를 광고 → 원격에서 호출 불가 (A2A_PUBLIC_BASE 설정 필요)")
        elif (adv.hostname, adv.port) != (req.hostname, req.port):
            rep.add("C4", "광고 URL", "WARN", f"접근 {url} ≠ 광고 {usable[0][2]} (게이트웨이/프록시 뒤라면 정상일 수 있음)")
        else:
            rep.add("C4", "광고 URL", "PASS", usable[0][2])

        # C5 ------------------------------------------------------------
        schemes = list(card.security_schemes.keys())
        if not schemes:
            rep.add("C5", "인증", "WARN", "인증 없음 (PoC 는 OK, 서비스 전에는 필수)")
        elif api_key or "X-API-Key" in http.headers:
            rep.add("C5", "인증", "PASS", f"schemes={schemes}, 자격증명 보유")
        else:
            rep.add("C5", "인증", "FAIL", f"schemes={schemes} 인데 자격증명 없음")

        # C6/C7/C8 -------------------------------------------------------
        agent = await RemoteAgent.connect(url, http=http)
        text = sample_input
        if text is None and sample_data is None:
            ex = next((e for s in card.skills for e in s.examples), "hello")
            text = ex
        events: list[dict] = []

        async def on_event(ev):
            events.append(ev)

        t0 = time.perf_counter()
        res = await agent.send(text or "", sample_data, timeout=timeout, on_event=on_event)
        rep.latency_ms = int((time.perf_counter() - t0) * 1000)
        if res.ok:
            rep.add("C6", "실제 호출", "PASS", f"state={res.state}, {rep.latency_ms}ms, events={res.event_count}")
        elif res.needs_input:
            rep.add("C6", "실제 호출", "WARN", f"input-required: {res.question!r} (multi-turn 필요)")
        else:
            rep.add("C6", "실제 호출", "FAIL", f"state={res.state} {res.error[:200]}")

        if res.text or res.data:
            rep.sample_output = res.text or str(res.data)
            rep.add("C7", "결과 추출", "PASS", f"text={len(res.text)}자, data_keys={list(res.data)[:6]}")
        else:
            rep.add("C7", "결과 추출", "FAIL" if res.ok else "SKIP", "아티팩트/메시지에 text/data 없음")

        called = res.ok or res.needs_input
        if not called:
            rep.add("C8", "스트리밍", "SKIP", "호출 실패로 확인 불가")
        elif card.capabilities.streaming:
            rep.add("C8", "스트리밍", "PASS" if res.event_count > 1 else "WARN", f"SSE 이벤트 {res.event_count}개")
        else:
            rep.add("C8", "스트리밍", "SKIP", "streaming 미지원 → 동기 호출만")

        # C9 -------------------------------------------------------------
        if not called:
            rep.add("C9", "작업 조회", "SKIP", "호출 실패로 확인 불가")
        elif res.task_id:
            try:
                t = await agent.get_task(res.task_id)
                rep.add("C9", "작업 조회", "PASS", f"GetTask → {t.get('status', {}).get('state')}")
            except Exception as e:
                rep.add("C9", "작업 조회", "WARN", f"GetTask 실패: {type(e).__name__}: {str(e)[:120]}")
        else:
            rep.add("C9", "작업 조회", "SKIP", "Task 없이 Message 로 응답하는 에이전트")

        # C10 ------------------------------------------------------------
        if check_errors and called:
            try:
                bad = await agent.send("", {"__probe_invalid__": True, "expression": "1/0", "numbers": []}, timeout=30)
                if bad.state in ("failed", "rejected", "input-required", "completed"):
                    rep.add("C10", "오류 처리", "PASS", f"잘못된 입력 → state={bad.state}")
                else:
                    rep.add("C10", "오류 처리", "WARN", f"잘못된 입력 → {bad.state} {bad.error[:100]}")
            except Exception as e:
                rep.add("C10", "오류 처리", "WARN", f"{type(e).__name__}")
        return _finish(rep)
    finally:
        if own:
            await http.aclose()


def _finish(rep: ProbeReport) -> ProbeReport:
    st = [c.status for c in rep.checks]
    if "FAIL" in st:
        rep.verdict = "NOT_USABLE"
    elif "WARN" in st:
        rep.verdict = "USABLE_WITH_WARNINGS"
    else:
        rep.verdict = "USABLE"
    return rep
