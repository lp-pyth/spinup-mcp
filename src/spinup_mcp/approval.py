"""Human approval, given on a local web page that the agent never gets the address of.

A `confirm=True` argument is no safeguard: the model fills it in itself. Here the decision comes from a
click in the user's browser, and it counts once, for exactly the action shown.
"""

import asyncio
import html
import secrets
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from urllib.parse import parse_qs

from .errors import SpinupError


@dataclass(frozen=True)
class Action:
    """What the user is asked to approve. Two actions are the same only if every detail is."""

    title: str
    details: tuple[tuple[str, str], ...]
    button: str
    warning: str = ""


class Decision(Enum):
    APPROVED = "approved"
    DECLINED = "declined"
    PENDING = "pending"


@dataclass
class _Request:
    action: Action
    expires: float
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    decision: Decision = Decision.PENDING


class ApprovalGate:
    def __init__(
        self,
        open_page: Callable[[str], bool] = webbrowser.open,
        wait: float = 45,  # MCP clients often give up on a call after 60 seconds
        lifetime: float = 600,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._open_page = open_page
        self._wait = wait
        self._lifetime = lifetime
        self._clock = clock
        self._requests: dict[str, _Request] = {}  # by token
        self._lock = Lock()  # the pages are served from other threads
        self._server: ThreadingHTTPServer | None = None

    async def ask(self, action: Action) -> Decision:
        """Shows the action and waits a while. PENDING means: ask again, the same page stays valid."""
        request, is_new = self._find_or_add(action)
        if is_new:
            url = f"http://127.0.0.1:{self._port()}/{request.token}"
            if not await asyncio.to_thread(self._open_page, url):
                self._remove(request)
                raise SpinupError("No browser could be opened for the user's approval, so nothing was done.")
        deadline = self._clock() + self._wait
        while request.decision is Decision.PENDING and self._clock() < deadline:  # noqa: ASYNC110 (set by a thread)
            await asyncio.sleep(0.05)
        return self._take(request)

    def close(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def _find_or_add(self, action: Action) -> tuple[_Request, bool]:
        with self._lock:
            now = self._clock()
            self._requests = {token: r for token, r in self._requests.items() if r.expires > now}
            for request in self._requests.values():
                if request.action == action:
                    return request, False
            request = _Request(action, now + self._lifetime)
            self._requests[request.token] = request
            return request, True

    def _remove(self, request: _Request) -> bool:
        with self._lock:
            return self._requests.pop(request.token, None) is not None

    def _take(self, request: _Request) -> Decision:
        """Uses up a decision, so that of two waiting calls only one can act on it."""
        if request.decision is Decision.PENDING:
            return Decision.PENDING
        return request.decision if self._remove(request) else Decision.PENDING

    def _look_up(self, token: str) -> _Request | None:
        with self._lock:
            request = self._requests.get(token)
            return request if request and request.expires > self._clock() else None

    def _decide(self, token: str, decision: Decision) -> bool:
        with self._lock:
            request = self._requests.get(token)
            if not request or request.expires <= self._clock() or request.decision is not Decision.PENDING:
                return False
            request.decision = decision
            return True

    def _port(self) -> int:
        if not self._server:
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self))
            Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        return self._server.server_port


def _handler(gate: ApprovalGate) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            request = gate._look_up(self.path[1:]) if self._is_local() else None
            if not request:
                self._send(HTTPStatus.NOT_FOUND, _message("Nothing to approve", "This request has expired."))
            elif request.decision is not Decision.PENDING:
                self._send(HTTPStatus.OK, _message("Already decided", "You can close this tab."))
            else:
                self._send(HTTPStatus.OK, _question(request.action))

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "")
            body = self.rfile.read(min(int(length), 100)) if length.isdigit() else b""
            answer = parse_qs(body.decode("ascii", "replace")).get("decision", [""])[0]
            decision = {"approve": Decision.APPROVED, "decline": Decision.DECLINED}.get(answer)
            if not decision or not self._is_local() or not gate._decide(self.path[1:], decision):
                self._send(HTTPStatus.NOT_FOUND, _message("Nothing to approve", "This request has expired."))
            elif decision is Decision.APPROVED:
                self._send(HTTPStatus.OK, _message("Approved", "Spinup is working on it. You can close this tab."))
            else:
                self._send(HTTPStatus.OK, _message("Declined", "Nothing was changed. You can close this tab."))

        def _is_local(self) -> bool:
            """Stops other websites from reaching this page under a name of their own (DNS rebinding)."""
            here = f"127.0.0.1:{gate._port()}"
            return self.headers.get("Host") == here and self.headers.get("Origin") in {None, f"http://{here}"}

        def _send(self, status: HTTPStatus, page: str) -> None:
            data = page.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "same-origin")
            policy = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
            self.send_header("Content-Security-Policy", policy)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            """Silent: the address contains the token."""

    return Handler


_STYLE = """
:root { color-scheme: light dark; --ink: #1d1d1f; --muted: #6e6e73; --canvas: #f5f5f7; --card: #fff;
  --line: #e3e3e8; --accent: #2a5bd0; --warn: #8a4b00; --warn-bg: #fff4e5; }
@media (prefers-color-scheme: dark) { :root { --ink: #f5f5f7; --muted: #aeaeb2; --canvas: #1c1c1e;
  --card: #2c2c2e; --line: #48484a; --accent: #3b5fc4; --warn: #ffd8a8; --warn-bg: #4a3418; } }
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 16px; color: var(--ink);
  background: var(--canvas); font: 15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
main { width: 100%; max-width: 30rem; padding: 24px; background: var(--card); border: 1px solid var(--line);
  border-radius: 12px; }
h1 { margin: 0 0 16px; font-size: 22px; line-height: 1.3; overflow-wrap: anywhere; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 0 0 24px; }
dt { color: var(--muted); }
dd { margin: 0; font-weight: 500; overflow-wrap: anywhere; }
.warning { margin: 0 0 24px; padding: 12px; border-radius: 8px; color: var(--warn); background: var(--warn-bg); }
form { display: flex; justify-content: flex-end; gap: 8px; }
button { padding: 8px 16px; font: inherit; font-weight: 500; border: 1px solid var(--line); border-radius: 8px;
  color: var(--ink); background: transparent; cursor: pointer; }
button[value=approve] { color: #fff; background: var(--accent); border-color: var(--accent); }
"""


def _page(title: str, content: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)} - Spinup</title><style>{_STYLE}</style></head>"
        f"<body><main><h1>{html.escape(title)}</h1>{content}</main></body></html>"
    )


def _question(action: Action) -> str:
    rows = "".join(f"<dt>{html.escape(k)}</dt><dd>{html.escape(v)}</dd>" for k, v in action.details)
    warning = f'<p class="warning">{html.escape(action.warning)}</p>' if action.warning else ""
    return _page(
        action.title,
        f'<dl>{rows}</dl>{warning}<form method="post"><button name="decision" value="decline">Decline</button>'
        f'<button name="decision" value="approve">{html.escape(action.button)}</button></form>',
    )


def _message(title: str, text: str) -> str:
    return _page(title, f"<p>{html.escape(text)}</p>")
