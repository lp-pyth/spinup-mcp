"""The real clients against scripted answers in the format of the providers' API documentation."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest

from spinup_mcp.cloudflare import Cloudflare
from spinup_mcp.errors import OutcomeUnknown, SpinupError
from spinup_mcp.porkbun import Porkbun
from spinup_mcp.providers import Project, Zone

Answer = Callable[[httpx.Request], httpx.Response]
ZONE = Zone("z1", "active", ("ada.ns.cloudflare.com",))


class Script(httpx.MockTransport):
    """Gives the answers in order and keeps the requests."""

    def __init__(self, *answers: Any) -> None:
        self.requests: list[httpx.Request] = []
        self._answers = list(answers)
        super().__init__(self._answer)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    def body(self, index: int = 0) -> Any:
        return json.loads(self.requests[index].content)


def cf(result: Any) -> dict[str, Any]:
    return {"success": True, "errors": [], "result": result}


async def test_quote() -> None:
    answer = {"avail": "yes", "premium": "no", "price": "9.73", "minDuration": 2}
    answer["additional"] = {"renewal": {"price": "11.08"}}
    script = Script({"status": "SUCCESS", "domains": {"a.dev": answer}, "unresolved": ["b.dev"]})
    first, second = await Porkbun("key", "secret", script).quote(["a.dev", "b.dev"])
    assert (first.available, first.total, first.renewal_per_year) == (
        True,
        Decimal("19.46"),
        Decimal("11.08"),
    )
    assert second.available is None  # no answer is not "taken"
    assert script.body() == {"domains": ["a.dev", "b.dev"]}
    assert script.requests[0].headers["X-API-Key"] == "key" and "key" not in str(script.requests[0].url)


async def test_register_sends_exact_cents_and_retries_safely() -> None:
    script = Script(httpx.ReadTimeout("slow"), {"status": "SUCCESS", "orderId": 1})
    await Porkbun("key", "secret", script).register("a.dev", Decimal("12.87"))
    assert str(script.requests[0].url).endswith("/domain/create/a.dev")
    assert script.body() == {"cost": 1287, "agreeToTerms": "yes"}
    first, second = (request.headers["Idempotency-Key"] for request in script.requests)
    assert first == second


async def test_register_admits_an_unknown_outcome() -> None:
    script = Script(httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow"))
    with pytest.raises(OutcomeUnknown, match="may have happened"):
        await Porkbun("key", "secret", script).register("a.dev", Decimal(1))


async def test_porkbun_errors_are_readable() -> None:
    script = Script(httpx.Response(400, json={"status": "ERROR", "message": "Too poor.", "code": "INSUFFICIENT_FUNDS"}))
    with pytest.raises(SpinupError, match=r"Porkbun: Too poor\. \(INSUFFICIENT_FUNDS\)"):
        await Porkbun("key", "secret", script).register("a.dev", Decimal(1))


async def test_unreadable_answer() -> None:
    with pytest.raises(SpinupError, match=r"unreadable answer \(HTTP 502\)"):
        await Cloudflare("token", "acc", Script(httpx.Response(502, text="<html>"))).zone("a.dev")


async def test_zone() -> None:
    script = Script(cf([]), cf({"id": "z1", "status": "pending", "name_servers": ["Bob.ns.cloudflare.com"]}))
    cloudflare = Cloudflare("token", "acc", script)
    assert await cloudflare.zone("a.dev") is None
    assert await cloudflare.create_zone("a.dev") == Zone("z1", "pending", ("bob.ns.cloudflare.com",))
    assert script.requests[0].url.params["name"] == "a.dev"
    assert script.requests[0].headers["Authorization"] == "Bearer token"
    assert script.body(1) == {"name": "a.dev", "account": {"id": "acc"}, "type": "full"}


async def test_project() -> None:
    data = {
        "name": "a-dev",
        "subdomain": "a-dev-x1.pages.dev",
        "domains": ["a-dev-x1.pages.dev", "a.dev"],
        "source": {"type": "github", "config": {"owner": "octocat", "repo_name": "site"}},
        "production_branch": "main",
        "build_config": {"build_command": "npm run build", "destination_dir": "dist"},
    }
    script = Script(httpx.Response(404, json={"success": False, "errors": [{"code": 8000007}]}), cf(data))
    cloudflare = Cloudflare("token", "acc", script)
    assert await cloudflare.project("a-dev") is None
    project = await cloudflare.create_project("a-dev", "octocat", "site", "main", "npm run build", "dist")
    assert project == Project(
        "a-dev", "a-dev-x1.pages.dev", "octocat/site", ("a.dev",), "main", "npm run build", "dist"
    )
    assert script.body(1)["build_config"] == {"build_command": "npm run build", "destination_dir": "dist"}
    assert script.body(1)["source"]["config"]["repo_name"] == "site"


async def test_cname_and_deployment() -> None:
    deployment = {"latest_stage": {"name": "deploy", "status": "success"}, "url": "https://1.a-dev.pages.dev"}
    script = Script(cf({}), cf([deployment]), cf([]))
    cloudflare = Cloudflare("token", "acc", script)
    await cloudflare.add_cname(ZONE, "a.dev", "a-dev.pages.dev")
    assert script.body() == {
        "type": "CNAME",
        "name": "a.dev",
        "content": "a-dev.pages.dev",
        "proxied": True,
        "ttl": 1,
    }
    project = Project("a-dev", "a-dev.pages.dev", None, ())
    latest = await cloudflare.latest_deployment(project)
    assert latest and (latest.stage, latest.status) == ("deploy", "success")
    assert await cloudflare.latest_deployment(project) is None
    assert script.requests[1].url.params["env"] == "production"  # a preview must not count as live


async def test_all_dns_records_are_read() -> None:
    record = {"type": "A", "name": "a.dev", "content": "192.0.2.1"}
    script = Script(cf([record] * 100), cf([record]))
    assert len(await Cloudflare("token", "acc", script).records(ZONE)) == 101
    assert [request.url.params["page"] for request in script.requests] == ["1", "2"]


async def test_cloudflare_errors_are_readable() -> None:
    script = Script(httpx.Response(403, json={"success": False, "errors": [{"code": 9109, "message": "Unauthorized"}]}))
    with pytest.raises(SpinupError, match=r"Cloudflare: Unauthorized \(9109\)"):
        await Cloudflare("token", "acc", script).zone("a.dev")


@pytest.mark.parametrize("answer", [httpx.Response(504, text="<html>"), httpx.Response(502, json={"status": "ERROR"})])
async def test_gateway_error_during_a_purchase_is_an_unknown_outcome(answer: httpx.Response) -> None:
    script = Script(answer, httpx.Response(200, json={"status": "SUCCESS"}))
    await Porkbun("key", "secret", script).register("a.dev", Decimal(1))
    first, second = script.requests
    assert first.headers["Idempotency-Key"] == second.headers["Idempotency-Key"]
    with pytest.raises(OutcomeUnknown, match="may have happened"):
        await Porkbun("key", "secret", Script(answer, answer)).register("a.dev", Decimal(1))
