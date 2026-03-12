"""
Opens a local browser window to confirm payment/destructive actions.
Spins up a throwaway HTTP server, waits for user click, then shuts down.
"""

from __future__ import annotations

import asyncio
import html
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from typing import Any


class _Handler(BaseHTTPRequestHandler):
    result: bool | None = None
    opts: dict[str, Any] = {}

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(_confirmation_page(self.opts).encode())

    def do_POST(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        if self.path == "/confirm":
            _Handler.result = True
            self.wfile.write(_result_page("Confirmed", "Spinup is proceeding. You can close this tab.").encode())
        else:
            _Handler.result = False
            self.wfile.write(_result_page("Cancelled", "Action cancelled. You can close this tab.").encode())

    def log_message(self, *_args: Any) -> None:
        pass  # silence request logs


async def request_confirmation(
    title: str,
    description: str,
    details: dict[str, str],
    confirm_label: str = "Confirm & Proceed",
    cancel_label: str = "Cancel",
) -> bool:
    """Open a browser confirmation page and return True if user confirms."""
    _Handler.result = None
    _Handler.opts = {
        "title": title,
        "description": description,
        "details": details,
        "confirm_label": confirm_label,
        "cancel_label": cancel_label,
    }

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}"

    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    webbrowser.open(url)

    try:
        for _ in range(300):  # 5 min timeout
            if _Handler.result is not None:
                return _Handler.result
            await asyncio.sleep(1)
        return False
    finally:
        server.shutdown()


def _esc(s: str) -> str:
    return html.escape(s)


def _confirmation_page(opts: dict[str, Any]) -> str:
    rows = "".join(
        f'<tr><td class="label">{_esc(k)}</td><td class="value">{_esc(v)}</td></tr>'
        for k, v in opts["details"].items()
    )
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Spinup — Confirm</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#0f172a;color:#f1f5f9;display:flex;align-items:center;justify-content:center;min-height:100vh}}
.card{{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:40px;max-width:480px;width:100%}}
h1{{font-size:1.5rem;margin-bottom:8px}}
.desc{{color:#94a3b8;margin-bottom:24px;line-height:1.5}}
table{{margin-bottom:32px;width:100%}}
.label{{padding:8px 16px 8px 0;color:#6b7280;font-weight:500}}
.value{{padding:8px 0;font-weight:600}}
.actions{{display:flex;gap:12px}}
button{{flex:1;padding:12px 24px;border:none;border-radius:8px;font-size:1rem;font-weight:600;cursor:pointer;transition:opacity .15s}}
.confirm{{background:#22c55e;color:#fff}}
.cancel{{background:#334155;color:#94a3b8}}
button:hover{{opacity:.85}}
.logo{{font-size:.875rem;letter-spacing:.05em;color:#64748b;margin-bottom:16px;text-transform:uppercase}}
</style></head><body>
<div class="card">
  <div class="logo">⚡ Spinup</div>
  <h1>{_esc(opts["title"])}</h1>
  <p class="desc">{_esc(opts["description"])}</p>
  <table>{rows}</table>
  <div class="actions">
    <form method="POST" action="/cancel" style="flex:1;display:flex"><button class="cancel" style="flex:1">{_esc(opts["cancel_label"])}</button></form>
    <form method="POST" action="/confirm" style="flex:1;display:flex"><button class="confirm" style="flex:1">{_esc(opts["confirm_label"])}</button></form>
  </div>
</div></body></html>"""


def _result_page(title: str, message: str) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Spinup</title>
<style>*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#0f172a;color:#f1f5f9;display:flex;align-items:center;justify-content:center;min-height:100vh}}.card{{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:40px;max-width:480px;text-align:center}}h1{{font-size:1.5rem;margin-bottom:12px}}p{{color:#94a3b8}}</style></head><body>
<div class="card"><h1>{_esc(title)}</h1><p>{_esc(message)}</p></div></body></html>"""
