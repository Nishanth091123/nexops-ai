"""TEST DOUBLE for the end-to-end suite: a scripted OpenAI-compatible endpoint on 127.0.0.1.

It lets the end-to-end tests drive the real AI screens end to end (gateway, fallback provider,
streaming, citations, usage logging) without an API key. Its replies are canned and say nothing
about real model quality. Never point a real deployment at it.

    python3 e2e/support/fake_llm.py 9900
    FALLBACK_LLM_BASE_URL=http://127.0.0.1:9900 FALLBACK_LLM_MODEL=scripted-test-double make api
"""

from __future__ import annotations

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLASSIFY = {
    "category": "Network",
    "subcategory": "VPN",
    "priority": "P2",
    "severity": "medium",
    "urgency_score": 0.7,
    "confidence": 0.78,
    "reasons": [
        "The description says the VPN 'drops every few minutes'.",
        "Remote work is blocked for one person, so P2 rather than P1.",
    ],
}
SUMMARY = {
    "title": "VPN disconnects every few minutes",
    "description": "User reports the VPN drops every few minutes when working from home. "
    "Copilot suggested the TCP profile; the problem continues.",
}
ANSWER = (
    "Open the VPN client, sign out and sign in again with your work account [1].\n"
    "If it still drops every few minutes, switch the connection profile to TCP [1]."
)
SOLUTION = (
    "1. Ask the user to switch the VPN profile to TCP, which avoids drops on home routers [1].\n"
    "2. If drops continue, reinstall the VPN client and check the user's certificate [2]."
)


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/v1/models":
            self._send(200, json.dumps({"data": [{"id": "scripted-test-double"}]}).encode())
        else:
            self._send(404, b"{}")

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/v1/chat/completions":
            self._send(404, b"{}")
            return
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        system = req["messages"][0]["content"].lower()
        if req.get("stream"):
            chunks = [ANSWER[i : i + 18] for i in range(0, len(ANSWER), 18)]
            lines = [
                f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n" for c in chunks
            ]
            usage = {"prompt_tokens": 420, "completion_tokens": 60}
            lines.append(f"data: {json.dumps({'choices': [], 'usage': usage})}\n\n")
            lines.append("data: [DONE]\n\n")
            self._send(200, "".join(lines).encode(), "text/event-stream")
            return
        if "automation workflows" in system:
            # Action proposal: unlock Karthik's account when asked to, using the opaque id the
            # server listed (emails are redacted before they reach any model).
            user = req["messages"][-1]["content"]
            found = re.search(r"(acct-\d{3}) = Karthik Subramanian", user)
            wants = "unlock" in user.lower() and found
            text = json.dumps(
                {
                    "workflow_key": "unlock_account" if wants else "none",
                    "account": found.group(1) if found else None,
                    "justification": "Karthik is locked out after failed sign-ins.",
                }
            )
        elif "draft one message" in system:
            text = json.dumps(
                {"text": "Hi Karthik, the new charger is on its way. I will update you here."}
            )
        elif "management report" in system:
            text = json.dumps(
                {
                    "summary": "Laptop charger stopped working; replaced it.",
                    "root_cause": "Faulty charger cable.",
                    "fix": "Replaced the charger and confirmed the laptop charges.",
                    "parts_used": "1 x 65W USB-C charger",
                }
            )
        elif "triage" in system:
            text = json.dumps(CLASSIFY)
        elif "summar" in system:
            text = json.dumps(SUMMARY)
        else:
            text = SOLUTION
        body = {
            "choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 300, "completion_tokens": 80},
        }
        self._send(200, json.dumps(body).encode())

    def log_message(self, *args: object) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9900
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
