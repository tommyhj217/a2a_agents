"""[02] 와이어 포맷: SDK 없이 순수 HTTP 로 A2A 호출해 보기.

A2A 는 결국 'HTTP + JSON(-RPC) + SSE' 다. 어떤 언어/프레임워크든 이 형식만 맞추면 상호운용된다.

  - JSON-RPC  : POST /       {"method": "SendMessage", ...}         헤더 A2A-Version: 1.0
  - 스트리밍  : POST /       {"method": "SendStreamingMessage"}     → text/event-stream (SSE)
  - REST      : POST /message:send
  - 작업 조회 : {"method": "GetTask", "params": {"id": ...}}
"""

import asyncio
import json
import sys
import uuid

import _common  # noqa: F401
import httpx

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:9105"
H = {"A2A-Version": "1.0", "Content-Type": "application/json"}


def msg(text=None, data=None):
    parts = []
    if text:
        parts.append({"text": text})
    if data:
        parts.append({"data": data})
    return {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": parts}


async def main():
    async with httpx.AsyncClient(timeout=60) as http:
        _common.title("1) JSON-RPC SendMessage (동기: 끝난 Task 한 개를 받음)")
        body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": msg("(3+4)*12")}}
        print("→ 요청:", json.dumps(body, ensure_ascii=False))
        r = (await http.post(URL + "/", json=body, headers=H)).json()
        task = r["result"]["task"]
        print("← 상태:", task["status"]["state"])
        print("← 아티팩트 parts:", json.dumps(task["artifacts"][0]["parts"], ensure_ascii=False))

        _common.title("2) JSON-RPC SendStreamingMessage (SSE 로 이벤트가 하나씩 도착)")
        body = {"jsonrpc": "2.0", "id": 2, "method": "SendStreamingMessage", "params": {"message": msg(data={"numbers": [3, 1, 4, 1, 5]})}}
        async with http.stream("POST", URL + "/", json=body, headers=H) as resp:
            async for line in resp.aiter_lines():
                if line.startswith("data:"):
                    ev = json.loads(line[5:])["result"]
                    kind = next(iter(ev))
                    print(f"← SSE [{kind}] {json.dumps(ev[kind], ensure_ascii=False)[:160]}")

        _common.title("3) GetTask: task_id 로 나중에 결과 다시 가져오기 (비동기/폴링 패턴)")
        body = {"jsonrpc": "2.0", "id": 3, "method": "GetTask", "params": {"id": task["id"]}}
        r = (await http.post(URL + "/", json=body, headers=H)).json()
        print("← GetTask:", r["result"]["status"]["state"], r["result"]["artifacts"][0]["parts"][0])

        _common.title("4) REST 바인딩: POST /message:send (같은 서버, 다른 바인딩)")
        r = (await http.post(URL + "/message:send", json={"message": msg("2**10")}, headers=H)).json()
        print("←", r["task"]["artifacts"][0]["parts"])

        _common.title("5) 오류: 잘못된 입력 → 서버는 죽지 않고 'rejected' 상태로 응답")
        body = {"jsonrpc": "2.0", "id": 5, "method": "SendMessage", "params": {"message": msg("__import__('os')")}}
        r = (await http.post(URL + "/", json=body, headers=H)).json()
        st = r["result"]["task"]["status"]
        print("←", st["state"], st.get("message", {}).get("parts"))


asyncio.run(main())
