"""로컬에서 모든 에이전트(각각 별도 프로세스 = 분산 흉내) + 오케스트레이터를 띄운다.

  python -m a2a_lab.launcher                 # 5개 에이전트 + 오케스트레이터(9100)
  python -m a2a_lab.launcher --only calculator,writer --no-orchestrator

각 에이전트는 독립된 OS 프로세스/포트로 실행되므로, 실제로는 서로 다른 서버/컨테이너/클라우드에
흩어져 있어도 오케스트레이터 입장에서는 'URL 만 다른' 동일한 상황이다.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time

import httpx

from a2a_lab.agents import AGENT_MODULES
from a2a_lab.config import DEFAULT_AGENT_PORTS, ORCHESTRATOR_PORT


def wait_healthy(url: str, timeout: float = 20) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            if httpx.get(url + "/healthz", timeout=1).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    return False


def start_all(only: list[str] | None = None, orchestrator: bool = True, quiet: bool = False) -> list[subprocess.Popen]:
    env = {**os.environ, "OTEL_INSTRUMENTATION_A2A_SDK_ENABLED": "false", "PYTHONUNBUFFERED": "1"}
    procs: list[tuple[str, str, subprocess.Popen]] = []
    out = subprocess.DEVNULL if quiet else None
    names = only or list(AGENT_MODULES)
    for n in names:
        port = DEFAULT_AGENT_PORTS[n]
        p = subprocess.Popen([sys.executable, "-m", AGENT_MODULES[n]], env={**env, "PORT": str(port)}, stdout=out, stderr=out)
        procs.append((n, f"http://127.0.0.1:{port}", p))
    for n, url, _ in procs:
        ok = wait_healthy(url)
        print(f"  {'✔' if ok else '✘'} {n:<11} {url}")
    if orchestrator:
        if only and "A2A_AGENT_URLS" not in os.environ:
            env["A2A_AGENT_URLS"] = ",".join(u for _, u, _ in procs)
        p = subprocess.Popen([sys.executable, "-m", "a2a_lab.orchestrator.api"], env={**env, "PORT": str(ORCHESTRATOR_PORT)}, stdout=out, stderr=out)
        url = f"http://127.0.0.1:{ORCHESTRATOR_PORT}"
        procs.append(("orchestrator", url, p))
        ok = wait_healthy(url)
        print(f"  {'✔' if ok else '✘'} {'orchestrator':<11} {url}   ← 대시보드: {url}/")
    return [p for _, _, p in procs]


def stop_all(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        if p.poll() is None:
            p.send_signal(signal.SIGINT)
    for p in procs:
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="콤마 구분 에이전트 이름")
    ap.add_argument("--no-orchestrator", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    print("A2A Lab 에이전트 기동 중…")
    procs = start_all(a.only.split(",") if a.only else None, not a.no_orchestrator, a.quiet)
    print("Ctrl+C 로 종료")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
        print("어떤 프로세스가 종료되어 전체를 내립니다.")
    except KeyboardInterrupt:
        pass
    finally:
        stop_all(procs)


if __name__ == "__main__":
    main()
