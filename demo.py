"""Plays the whole flow through a real MCP client, with imaginary providers: no keys, no costs.

uv run demo.py             approves by itself, by clicking the approval pages like a user would
uv run demo.py --browser   opens the approval pages in your browser and waits for you
"""

import argparse
import asyncio
import json
import webbrowser
from typing import Any

import httpx
from mcp.client.client import Client

from spinup_mcp.approval import ApprovalGate
from spinup_mcp.server import connect_demo, create_server

DOMAIN = "my-side-project.dev"
STEPS: list[tuple[str, dict[str, Any]]] = [
    ("check_domains", {"domains": [DOMAIN, "example.com"]}),
    ("register_domain", {"domain": DOMAIN}),
    ("deploy_repo", {"domain": DOMAIN, "repo": "https://github.com/octocat/Hello-World", "branch": "master"}),
    ("get_status", {"domain": DOMAIN}),
    ("teardown", {"domain": DOMAIN}),
]


def click_approve(url: str) -> bool:
    print("   [user clicks approve in the browser]")
    return httpx.post(url, data={"decision": "approve"}).is_success


async def main(browser: bool) -> None:
    gate = ApprovalGate(open_page=webbrowser.open if browser else click_approve)
    try:
        async with Client(create_server(lambda: connect_demo(gate))) as client:
            for tool, arguments in STEPS:
                print(f"\n-> {tool} {json.dumps(arguments)}")
                while True:
                    result = await client.call_tool(tool, arguments)
                    answer = result.structured_content or {}
                    if answer.get("status") != "waiting_for_approval":
                        break
                if result.is_error or answer.get("status", "done") != "done":
                    raise SystemExit(f"{tool} failed: {result.content}")
                print(json.dumps(answer.get("result", answer), indent=2))
    finally:
        gate.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--browser", action="store_true")
    asyncio.run(main(parser.parse_args().browser))
