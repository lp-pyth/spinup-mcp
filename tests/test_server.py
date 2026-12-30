import json
import os
import subprocess
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest
from mcp.client.client import Client

from spinup_mcp.approval import ApprovalGate
from spinup_mcp.config import KEYS, load_max_price, load_settings
from spinup_mcp.errors import SpinupError
from spinup_mcp.server import connect, connect_demo, create_server

from .conftest import User

READ_ONLY = {"check_domains", "get_status"}
WRITING = {"register_domain", "connect_domain", "deploy_repo", "teardown"}


async def test_tools(make_gate: Callable[..., ApprovalGate]) -> None:
    async with Client(create_server(lambda: connect_demo(make_gate()))) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == READ_ONLY | WRITING
        for name, tool in tools.items():
            assert tool.annotations and tool.annotations.read_only_hint is (name in READ_ONLY)
            arguments = " ".join(tool.input_schema["properties"])
            # The agent can neither approve by itself nor be handed a key.
            assert not any(word in arguments for word in ("confirm", "approve", "key", "token", "secret"))


async def test_purchase_through_mcp(make_gate: Callable[..., ApprovalGate]) -> None:
    async with Client(create_server(lambda: connect_demo(make_gate()))) as client:
        result = await client.call_tool("register_domain", {"domain": "a.dev"})
        assert result.structured_content and result.structured_content["status"] == "done"


async def test_the_agent_never_sees_the_approval_address(make_gate: Callable[..., ApprovalGate], user: User) -> None:
    user.answer = None
    async with Client(create_server(lambda: connect_demo(make_gate()))) as client:
        result = await client.call_tool("register_domain", {"domain": "a.dev"})
        assert "waiting_for_approval" in str(result)
        assert "127.0.0.1" not in str(result)


async def test_missing_keys_are_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)
    async with Client(create_server(connect)) as client:
        result = await client.call_tool("get_status", {"domain": "a.dev"})
        assert result.is_error and "PORKBUN_API_KEY" in str(result.content)


def test_settings() -> None:
    settings = load_settings({key: f"value-{key}" for key in KEYS})
    assert settings.porkbun_api_key == "value-PORKBUN_API_KEY"
    assert settings.cloudflare_account_id == "value-CLOUDFLARE_ACCOUNT_ID"
    assert "value" not in repr(settings)
    assert load_max_price({}) == Decimal(50)
    for bad in ("abc", "-1", "NaN", "Infinity"):
        with pytest.raises(SpinupError):
            load_max_price({"SPINUP_MAX_PRICE_USD": bad})


def test_stdout_carries_only_the_protocol() -> None:
    """Starts the installed command like an MCP client does."""
    params = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params}
    command = [str(Path(sys.executable).parent / "spinup-mcp"), "--demo"]
    done = subprocess.run(  # noqa: S603
        command,
        input=json.dumps(hello) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ},
    )
    lines = [json.loads(line) for line in done.stdout.splitlines()]
    assert lines and lines[0]["result"]["serverInfo"]["name"] == "spinup"
