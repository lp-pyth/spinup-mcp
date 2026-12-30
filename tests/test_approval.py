import asyncio
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx
import pytest

from spinup_mcp.approval import Action, ApprovalGate, Decision
from spinup_mcp.errors import SpinupError

from .conftest import User

ACTION = Action("Buy a.dev?", (("Price", "$12.87"),), "Buy")
MakeGate = Callable[..., ApprovalGate]


async def test_click_decides(user: User, make_gate: MakeGate) -> None:
    gate = make_gate()
    assert await gate.ask(ACTION) is Decision.APPROVED
    assert "Buy a.dev?" in user.pages[0] and "$12.87" in user.pages[0]
    user.answer = "decline"
    assert await gate.ask(ACTION) is Decision.DECLINED


async def test_approval_counts_once(user: User, make_gate: MakeGate) -> None:
    gate = make_gate()
    assert await gate.ask(ACTION) is Decision.APPROVED
    user.answer = None
    assert await gate.ask(ACTION) is Decision.PENDING
    assert len(user.urls) == 2


async def test_late_click_is_picked_up_by_the_next_call(user: User, make_gate: MakeGate) -> None:
    gate = make_gate()
    user.answer = None
    assert await gate.ask(ACTION) is Decision.PENDING
    user.click("approve")
    assert await gate.ask(ACTION) is Decision.APPROVED
    assert len(user.urls) == 1  # no second page


async def test_approval_does_not_cover_a_changed_action(user: User, make_gate: MakeGate) -> None:
    gate = make_gate()
    user.answer = None
    await gate.ask(ACTION)
    user.click("approve")
    dearer = Action(ACTION.title, (("Price", "$99.00"),), ACTION.button)
    assert await gate.ask(dearer) is Decision.PENDING


async def test_two_waiting_calls_share_one_approval(user: User, make_gate: MakeGate) -> None:
    gate = make_gate(wait=1)
    user.answer = None
    calls = [asyncio.create_task(gate.ask(ACTION)) for _ in range(2)]
    while not user.pages:
        await asyncio.sleep(0.01)
    await asyncio.to_thread(user.click, "approve")
    assert sorted(d.value for d in await asyncio.gather(*calls)) == ["approved", "pending"]


async def test_request_expires(user: User, make_gate: MakeGate) -> None:
    now = [0.0]
    gate = make_gate(wait=0, lifetime=600, clock=lambda: now[0])
    user.answer = None
    await gate.ask(ACTION)
    now[0] = 601
    assert user.click("approve").status_code == 404
    assert await gate.ask(ACTION) is Decision.PENDING
    assert len(user.urls) == 2


async def test_decision_is_final(user: User, make_gate: MakeGate) -> None:
    gate = make_gate(wait=0)
    user.answer = None
    await gate.ask(ACTION)
    assert user.click("decline").status_code == 200
    assert user.click("approve").status_code == 404
    assert await gate.ask(ACTION) is Decision.DECLINED


async def test_foreign_requests_are_refused(user: User, make_gate: MakeGate) -> None:
    gate = make_gate(wait=0)
    user.answer = None
    await gate.ask(ACTION)
    url, form = user.urls[0], {"decision": "approve"}
    parts = urlsplit(url)
    assert httpx.post(f"http://{parts.netloc}/guessed", data=form).status_code == 404
    assert httpx.post(url, data=form, headers={"Host": "evil.example"}).status_code == 404
    assert httpx.post(url, data=form, headers={"Origin": "https://evil.example"}).status_code == 404
    assert await gate.ask(ACTION) is Decision.PENDING


async def test_details_are_escaped(user: User, make_gate: MakeGate) -> None:
    await make_gate().ask(Action("<script>", (("<b>", "<img>"),), "<i>"))
    assert not any(tag in user.pages[0] for tag in ("<script>", "<b>", "<img>", "<i>"))


async def test_no_browser_means_no_action(make_gate: MakeGate) -> None:
    with pytest.raises(SpinupError, match="nothing was done"):
        await make_gate(open_page=lambda url: False).ask(ACTION)
