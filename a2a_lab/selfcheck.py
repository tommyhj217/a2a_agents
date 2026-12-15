"""원클릭 자가 진단: "A2A 원리 → 오케스트레이션 → 내 에이전트 붙이기"가 이 PC에서 실제로 되는지 확인.

  python -m a2a_lab.selfcheck            # 전체 (Mock LLM, 오프라인) — Windows/macOS/Linux 공통
  python -m a2a_lab.selfcheck --azure    # .env 의 Azure OpenAI 로 실행 (실제 LLM)
  python -m a2a_lab.selfcheck --ports    # 포트(9100~9106) 사용 가능 여부만 점검

실제 OS 프로세스 + TCP 포트로 에이전트 5개, 오케스트레이터, 템플릿 에이전트(templates/my_agent.py)를 띄우고
아래 항목을 차례로 검사한 뒤 모두 내린다. 하나라도 실패하면 종료 코드 1.

  [A] A2A 원리       발견(카드) · 와이어 포맷(JSON-RPC) · 실행/수집 · 스트리밍 · DataPart · multi-turn · GetTask · 판별
  [B] 오케스트레이션  순차 · 병렬 · 자동 계획 · 리뷰 루프 · 계층형(오케스트레이터도 A2A 에이전트)
  [C] 내 에이전트    템플릿 기동 → 판별 → 실행 중인 오케스트레이터에 등록 → 호출 → 기존 에이전트와 워크플로 연결
"""

from __future__ import annotations

import argparse
import asyncio
import os
import platform
import socket
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

from a2a_lab import safe_console  # noqa: E402
from a2a_lab.config import DEFAULT_AGENT_PORTS, ORCHESTRATOR_PORT  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MY_PORT = 9106
MY_URL = f"http://127.0.0.1:{MY_PORT}"
ORCH = f"http://127.0.0.1:{ORCHESTRATOR_PORT}"
ALL_PORTS = [ORCHESTRATOR_PORT, *DEFAULT_AGENT_PORTS.values(), MY_PORT]

results: list[tuple[str, str, bool, str]] = []  # (id, title, ok, detail)


def line(cid: str, title: str, ok: bool, detail: str = "") -> None:
    results.append((cid, title, ok, detail))
    print(f"  {'✔' if ok else '✘'} {cid:<4} {title:<38} {detail}", flush=True)


async def check(cid: str, title: str, fn) -> object:
    t0 = time.perf_counter()
    try:
        detail = await fn()
        line(cid, title, True, f"{detail}  ({int((time.perf_counter() - t0) * 1000)}ms)")
        return detail
    except Exception as e:  # noqa: BLE001
        line(cid, title, False, f"{type(e).__name__}: {e}"[:200])
        if os.environ.get("SELFCHECK_DEBUG"):
            traceback.print_exc()
        return None


def ports_free() -> list[int]:
    busy = []
    for p in ALL_PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if os.name != "nt":  # uvicorn 과 같은 조건(TIME_WAIT 는 충돌 아님). Windows 에선 이 옵션이 '사용 중' 포트도 통과시키므로 제외
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", p))
            except OSError:
                busy.append(p)
    return busy


def port_help(busy: list[int]) -> str:
    if os.name == "nt":
        return (
            f"사용 중인 포트: {busy}\n"
            "  - 이전 실행이 남아 있으면:  netstat -ano | findstr :9101   →  taskkill /PID <PID> /F\n"
            "  - Hyper-V/WSL 이 예약한 범위인지:  netsh interface ipv4 show excludedportrange protocol=tcp"
        )
    return f"사용 중인 포트: {busy}\n  - 확인:  lsof -i :9101   →  kill <PID>"


def section(t: str) -> None:
    print(f"\n{t}\n" + "-" * 78, flush=True)


async def run_checks() -> None:
    import httpx

    from a2a_lab.orchestrator import patterns
    from a2a_lab.orchestrator.client import RemoteAgent
    from a2a_lab.orchestrator.engine import Plan, Step
    from a2a_lab.orchestrator.probe import probe
    from a2a_lab.orchestrator.service import Orchestrator

    o = await Orchestrator().start()
    rest = httpx.AsyncClient(timeout=180)
    try:
        # ------------------------------------------------------------------ A
        section("[A] A2A 원리 — 분산된 에이전트를 발견하고 실행하고 결과를 받는다")

        async def a1():
            names = sorted(o.registry.agents)
            assert len(names) == 5, f"5개 기대, 발견: {names} / 실패: {[s.error for s in o.registry.status if not s.ok]}"
            return ", ".join(names)

        await check("A1", "발견: Agent Card 5개", a1)

        async def a2():
            body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": {
                "messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": "6*7"}]}}}
            r = (await rest.post(f"http://127.0.0.1:{DEFAULT_AGENT_PORTS['calculator']}/", json=body, headers={"A2A-Version": "1.0"})).json()
            task = r["result"]["task"]
            assert task["status"]["state"] == "TASK_STATE_COMPLETED", task["status"]
            return f"SDK 없이 HTTP JSON-RPC 로 SendMessage → {task['artifacts'][0]['parts'][0].get('text')}"

        await check("A2", "와이어 포맷: 순수 JSON-RPC", a2)

        async def a3():
            r = await o.registry.get("calculator").send("(3+4)*12")
            assert r.ok and r.data["value"] == 84, r.to_dict()
            return f"RemoteAgent.send → value={r.data['value']:g}, SSE 이벤트 {r.event_count}개"

        await check("A3", "실행·수집 + 스트리밍", a3)

        async def a4():
            r = await o.registry.get("calculator").send("", {"numbers": [3, 1, 4, 1, 5]})
            assert r.ok and abs(r.data["mean"] - 2.8) < 1e-9, r.to_dict()
            return f"DataPart 입력/출력 → mean={r.data['mean']:g}"

        await check("A4", "구조화 데이터(DataPart)", a4)

        async def a5():
            t = o.registry.get("translator")
            r1 = await t.send("안녕하세요")
            assert r1.needs_input, f"input-required 기대, state={r1.state}"
            r2 = await t.send("en", task_id=r1.task_id, context_id=r1.context_id)
            assert r2.ok and r2.task_id == r1.task_id, r2.to_dict()
            return f"되물음 '{r1.question[:24]}…' → 같은 task 로 재개 → completed"

        await check("A5", "multi-turn (input-required)", a5)

        async def a6():
            verdicts = {}
            for name, port in DEFAULT_AGENT_PORTS.items():
                rep = await probe(f"http://127.0.0.1:{port}", check_errors=name == "calculator")
                verdicts[name] = rep.verdict
            bad = {k: v for k, v in verdicts.items() if v == "NOT_USABLE"}
            assert not bad, bad
            return "C1~C10 통과(경고=인증 없음): " + ", ".join(f"{k}" for k in verdicts)

        await check("A6", "판별(probe) 5개 에이전트", a6)

        # ------------------------------------------------------------------ B
        section("[B] 오케스트레이션 — 여러 에이전트를 엮는다")

        async def run_mode(mode: str, goal: str):
            res = await o.run(goal, mode)
            assert res.get("status") in ("completed", "partial"), res.get("status")
            steps = res.get("steps") or {}
            seq = " → ".join(f"{k}({v['agent']})" for k, v in steps.items()) if steps else f"{len(res.get('rounds', []))} rounds"
            return f"{res['status']}: {seq}"[:110]

        await check("B1", "순차 파이프라인 (sequential)", lambda: run_mode("sequential", "A2A 소개"))
        await check("B2", "병렬 fan-out/fan-in (parallel)", lambda: run_mode("parallel", "A2A 도입"))
        await check("B3", "자동 계획 (auto planner)", lambda: run_mode("auto", "A2A 소개 글을 작성하고 영어로 번역해줘"))
        await check("B4", "생성-평가 반복 (review_loop)", lambda: run_mode("review_loop", "사내 문서 요약 에이전트 도입 제안서"))

        async def b5():
            oa = await RemoteAgent.connect(f"{ORCH}/a2a/", http=rest)
            r = await oa.send("(10+5)*2 계산해줘")
            assert r.ok and "30" in r.text, r.to_dict()
            return f"'{oa.name}' 를 A2A 로 호출 → {r.text.strip()[:40]}"

        await check("B5", "계층형: 오케스트레이터도 A2A 에이전트", b5)

        # ------------------------------------------------------------------ C
        section("[C] 내 에이전트 붙이기 — templates/my_agent.py")

        async def c1():
            async with httpx.AsyncClient(timeout=10) as h:
                card = (await h.get(f"{MY_URL}/.well-known/agent-card.json")).json()
            return f"{card['name']} @ {MY_URL}  skills={[s['id'] for s in card['skills']]}"

        await check("C1", "템플릿 에이전트 기동 + 카드", c1)

        async def c2():
            rep = await probe(MY_URL)
            assert rep.verdict != "NOT_USABLE", rep.render()
            fails = [c.id for c in rep.checks if c.status == "FAIL"]
            return f"{rep.verdict} (FAIL {fails or '없음'})"

        await check("C2", "판별(probe) 내 에이전트", c2)

        async def c3():
            d = (await rest.post(f"{ORCH}/api/agents/attach", json={"url": MY_URL})).json()
            assert d.get("attached"), d.get("error")
            ag = (await rest.get(f"{ORCH}/api/agents")).json()
            return f"실행 중인 오케스트레이터에 등록 key='{d['key']}', 이제 에이전트 {len(ag['agents'])}개"

        await check("C3", "오케스트레이터에 등록 (attach)", c3)

        async def c4():
            r = (await rest.post(f"{ORCH}/api/call", json={"agent": "my_agent", "text": "안녕 A2A 세계"})).json()
            assert r["ok"], r
            return f"REST /api/call → {r['text']}"

        await check("C4", "대시보드 경로로 호출", c4)

        async def c5():
            o2 = await Orchestrator([*o.urls, MY_URL]).start()
            try:
                plan = Plan(goal="내 에이전트 + 기존 에이전트", steps=[
                    Step("a", "my_agent", data={"text": "A2A 는 에이전트 간 표준 프로토콜"}),
                    Step("b", "my_agent", data={"text": "분산 에이전트 오케스트레이션"}),
                    Step("stats", "calculator", data={"numbers": ["{{steps.a.data.words}}", "{{steps.b.data.words}}"]}, depends_on=["a", "b"]),
                ])
                res = await o2.engine.run(plan)
                assert res.status == "completed", res.to_dict()
                st = res.to_dict()["steps"]["stats"]["result"]["data"]
                return f"my_agent ×2 (병렬) → calculator: 단어 수 합={st['sum']:g}"
            finally:
                await o2.close()

        await check("C5", "기존 에이전트와 워크플로 연결", c5)

        async def c6():
            o3 = await Orchestrator([*o.urls, MY_URL]).start()
            try:
                key, why = await patterns.route(o3.registry, "이 문장 글자수 세어줘 에코")
                assert key == "my_agent", f"{key} ({why})"
                return f"요청 → {key}  [{why[:60]}]"
            finally:
                await o3.close()

        await check("C6", "카드 skills 로 라우팅", c6)
    finally:
        await rest.aclose()
        await o.close()


def main() -> None:
    safe_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--azure", action="store_true", help=".env 의 Azure OpenAI 사용 (기본: Mock LLM)")
    ap.add_argument("--ports", action="store_true", help="포트 점검만")
    a = ap.parse_args()

    print("A2A Lab 자가 진단")
    print(f"  OS: {platform.system()} {platform.release()}   Python {platform.python_version()}   ({sys.executable})")
    if sys.version_info < (3, 11):
        print("  ✘ Python 3.11 이상이 필요합니다.")
        sys.exit(1)
    busy = ports_free()
    print(f"  포트 {ALL_PORTS[0]}~{ALL_PORTS[-1]}: {'모두 사용 가능' if not busy else '충돌'}")
    if busy:
        print("  ✘ " + port_help(busy))
        sys.exit(1)
    if a.ports:
        sys.exit(0)

    if not a.azure:
        os.environ["LLM_PROVIDER"] = "mock"
    from a2a_lab.launcher import start_all, stop_all, wait_healthy
    from a2a_lab.llm import get_llm

    print(f"  LLM: {get_llm().name}" + ("" if a.azure else "  (실제 모델로 하려면 --azure)"))
    os.environ.pop("A2A_EXTRA_AGENT_URLS", None)  # 진단은 기본 구성으로
    os.environ.pop("A2A_AGENT_URLS", None)

    procs: list[subprocess.Popen] = []
    t0 = time.perf_counter()
    try:
        section("[0] 프로세스 기동 (에이전트 5 + 오케스트레이터 + 템플릿 에이전트)")
        start_all(orchestrator=True, quiet=True, track=procs)
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        procs.append(subprocess.Popen([sys.executable, str(ROOT / "templates" / "my_agent.py"), "--port", str(MY_PORT)],
                                      env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        ok = wait_healthy(MY_URL)
        print(f"  {'✔' if ok else '✘'} my_agent    {MY_URL}")
        asyncio.run(run_checks())
    except KeyboardInterrupt:
        print("\n중단됨")
    finally:
        stop_all(procs)

    n_ok = sum(1 for r in results if r[2])
    print("\n" + "=" * 78)
    print(f"결과: {n_ok}/{len(results)} 통과   ({time.perf_counter() - t0:.1f}s)")
    failed = [r for r in results if not r[2]]
    if failed:
        print("실패 항목: " + ", ".join(f"{r[0]} {r[1]}" for r in failed))
        print("자세한 오류: SELFCHECK_DEBUG=1 (PowerShell: $env:SELFCHECK_DEBUG=1) 로 다시 실행")
    else:
        print("✔ 이 PC 에서 A2A 원리 · 오케스트레이션 · 내 에이전트 붙이기가 모두 동작합니다.")
    sys.exit(0 if results and not failed else 1)


if __name__ == "__main__":
    main()
