"""커맨드라인 도구.

  python -m a2a_lab.cli agents                       # 에이전트 발견 + 카드 요약
  python -m a2a_lab.cli card http://127.0.0.1:9101   # 카드 원문(JSON)
  python -m a2a_lab.cli probe http://127.0.0.1:9105  # 사용 가능 여부 판별 (여러 URL 가능, --all)
  python -m a2a_lab.cli call calculator "(3+4)*12"   # 단일 에이전트 호출 (--data '{"numbers":[1,2]}')
  python -m a2a_lab.cli plan "A2A 소개 글 작성하고 영어로 번역"
  python -m a2a_lab.cli run  "A2A 소개 글 작성하고 영어로 번역" --mode auto
  python -m a2a_lab.cli llm "안녕?"                  # Azure gpt-6 luna 연결 확인

내 에이전트 붙이기:
  python -m a2a_lab.cli call my "hello" --with http://127.0.0.1:9106   # 기본 5개 + 내 에이전트로 1회 실행
  python -m a2a_lab.cli attach http://127.0.0.1:9106                  # 실행 중인 오케스트레이터(대시보드)에 등록
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

from a2a_lab import safe_console  # noqa: E402
from a2a_lab.config import get_settings  # noqa: E402
from a2a_lab.llm import get_llm  # noqa: E402
from a2a_lab.orchestrator.probe import probe  # noqa: E402
from a2a_lab.orchestrator.service import MODES, Orchestrator  # noqa: E402


def jprint(o):
    print(json.dumps(o, ensure_ascii=False, indent=2, default=str))


async def _trace(ev: dict):
    t = ev.get("type")
    if t == "agent_event":
        txt = (ev.get("text") or "").replace("\n", " ")[:90]
        print(f"      ↳ {ev['agent']:<10} {ev['kind']:<15} {ev.get('state', ''):<15} {txt}")
    elif t in ("step_started", "step_finished", "step_skipped", "parallel_batch", "step_retry", "step_input_required", "plan_created"):
        extra = {k: v for k, v in ev.items() if k in ("agent", "status", "latency_ms", "steps", "reason", "question", "error") and v}
        if t == "plan_created":
            extra = {"steps": [f"{s['id']}({s['agent']})<-{s['depends_on']}" for s in ev["plan"]["steps"]], "why": ev["plan"].get("rationale")}
        print(f"{ev.get('t_ms', ''):>6}ms {t:<20} {ev.get('step', '')} {json.dumps(extra, ensure_ascii=False)}")


async def main_async(a) -> int:
    if a.cmd == "llm":
        llm = get_llm()
        print(f"provider: {llm.name}")
        r = await llm.complete("짧게 한국어로 답하세요.", a.text, hint="generic")
        print(f"[{r.model} · {r.latency_ms}ms · usage={r.usage}]\n{r.text}")
        return 0
    if a.cmd == "attach":
        import httpx

        async with httpx.AsyncClient(timeout=180) as c:
            try:
                r = await c.post(a.orchestrator.rstrip("/") + "/api/agents/attach", json={"url": a.url, "sample_input": a.input, "force": a.force})
            except httpx.HTTPError as e:
                print(f"✘ 오케스트레이터({a.orchestrator})에 연결 실패: {e}\n  먼저 'python -m a2a_lab.launcher' 로 띄우세요.")
                return 1
        d = r.json()
        print(f"판별: {d['probe']['verdict']}")
        for c in d["probe"]["checks"]:
            print(f"  {c['status']:<5} {c['id']:<4} {c['title']}  {c['detail'][:80]}")
        if d.get("attached"):
            print(f"\n✔ 등록 완료: key='{d['key']}'  → 대시보드/`/api/call` 에서 이 이름으로 호출, 플래너도 카드의 skills 를 보고 사용합니다.")
            return 0
        print(f"\n✘ 등록 안 됨: {d.get('error')}")
        return 1
    if a.cmd == "probe":
        urls = get_settings().agent_urls if a.all else a.urls
        worst = 0
        for u in urls:
            rep = await probe(u, sample_input=a.input, api_key=get_settings().api_key or None)
            print(rep.render() if not a.json else json.dumps(rep.to_dict(), ensure_ascii=False, indent=2))
            worst = max(worst, {"USABLE": 0, "USABLE_WITH_WARNINGS": 0, "NOT_USABLE": 1}[rep.verdict])
        return worst

    urls = get_settings().agent_urls + [u.rstrip("/") for u in (getattr(a, "with_urls", None) or [])]
    orch = await Orchestrator(urls).start()
    try:
        if a.cmd == "agents":
            for st in orch.registry.status:
                print(f"{'✔' if st.ok else '✘'} {st.url:<26} {st.name or st.error} ({st.latency_ms}ms)")
            for ag in orch.registry.agents.values():
                print(f"\n[{ag.key}] {ag.name} — {ag.card.description}  streaming={ag.streaming}")
                for s in ag.skills():
                    print(f"   - {s['id']}: {s['description']}")
        elif a.cmd == "card":
            ag = next((x for x in orch.registry.agents.values() if x.base_url == a.url.rstrip("/") or x.key == a.url), None)
            jprint(ag.card_dict() if ag else {"error": "not found"})
        elif a.cmd == "call":
            data = json.loads(a.data) if a.data else None
            r = await orch.registry.get(a.agent).send(a.text, data, task_id=a.task_id, context_id=a.context_id, on_event=_trace if a.verbose else None)
            jprint(r.to_dict())
            return 0 if r.ok or r.needs_input else 1
        elif a.cmd == "plan":
            jprint((await orch.plan(a.goal, a.mode)).to_dict())
        elif a.cmd == "run":
            res = await orch.run(a.goal, a.mode, on_event=_trace)
            print("\n" + "=" * 70)
            print(f"status: {res.get('status')}   duration: {res.get('duration_ms')}ms")
            if res.get("rounds"):
                jprint(res["rounds"])
            print("-" * 70 + "\n" + (res.get("final_text") or ""))
            if a.out:
                with open(a.out, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False, indent=2, default=str)
                print(f"\n전체 결과/트레이스 저장: {a.out}")
            return 0 if res.get("status") in ("completed", "partial") else 1
    finally:
        await orch.close()
    return 0


def _with(p) -> None:
    p.add_argument("--with", dest="with_urls", action="append", metavar="URL", help="기본 에이전트 외에 추가로 붙일 에이전트 URL (여러 번 가능)")


def main() -> None:
    ap = argparse.ArgumentParser(prog="a2a_lab")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("agents")
    _with(p)
    p = sub.add_parser("attach", help="실행 중인 오케스트레이터에 내 에이전트 URL 등록 (판별 후)")
    p.add_argument("url")
    p.add_argument("--orchestrator", default="http://127.0.0.1:9100")
    p.add_argument("--input", help="판별 때 보낼 샘플 입력")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("card")
    p.add_argument("url")
    p = sub.add_parser("probe")
    p.add_argument("urls", nargs="*")
    p.add_argument("--all", action="store_true", help="A2A_AGENT_URLS 전체")
    p.add_argument("--input")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("call")
    p.add_argument("agent")
    p.add_argument("text", nargs="?", default="")
    p.add_argument("--data")
    p.add_argument("--task-id")
    p.add_argument("--context-id")
    p.add_argument("-v", "--verbose", action="store_true")
    _with(p)
    for name in ("plan", "run"):
        p = sub.add_parser(name)
        p.add_argument("goal")
        p.add_argument("--mode", default="auto", choices=MODES)
        _with(p)
        if name == "run":
            p.add_argument("--out", help="결과 JSON 저장 경로")
    p = sub.add_parser("llm")
    p.add_argument("text", nargs="?", default="A2A 프로토콜을 한 문장으로 설명해줘")
    a = ap.parse_args()
    safe_console()
    sys.exit(asyncio.run(main_async(a)))


if __name__ == "__main__":
    main()
