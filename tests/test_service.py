from collections.abc import Awaitable, Callable
from decimal import Decimal

import pytest

from spinup_mcp.demo import CLOUDFLARE_NS, PRICES, DemoHost, DemoRegistrar
from spinup_mcp.errors import OutcomeUnknown, SpinupError
from spinup_mcp.providers import DnsRecord, Project, Quote
from spinup_mcp.service import Result, Spinup

from .conftest import User

DOMAIN = "my-site.dev"
REPO = "https://github.com/octocat/site"


def state(registrar: DemoRegistrar, host: DemoHost) -> str:
    return repr((registrar.owned, registrar.spent, host.zones, host.dns, host.projects))


async def deploy(spinup: Spinup, domain: str = DOMAIN, repo: str = REPO) -> Result:
    return await spinup.deploy_repo(domain, repo, "main", "npm run build", "dist")


async def test_whole_flow(spinup: Spinup, registrar: DemoRegistrar, host: DemoHost, user: User) -> None:
    assert (await spinup.register_domain(DOMAIN)).status == "done"
    assert registrar.owned[DOMAIN] == CLOUDFLARE_NS and registrar.spent == Decimal("12.87")
    assert (await deploy(spinup)).status == "done"
    status = await spinup.get_status(DOMAIN)
    assert status.live and status.repo == "octocat/site"
    assert (await spinup.teardown(DOMAIN)).status == "done"
    assert not host.zones and not host.projects
    assert DOMAIN in registrar.owned  # the registration stays
    assert len(user.pages) == 3


Call = Callable[[Spinup], Awaitable[Result]]
CHANGES: dict[str, Call] = {
    "register": lambda s: s.register_domain("new.dev"),
    "connect": lambda s: s.connect_domain("old.dev"),
    "deploy": lambda s: deploy(s, "ready.dev"),
    "teardown": lambda s: s.teardown("ready.dev"),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
@pytest.mark.parametrize(("answer", "status"), [("decline", "declined"), (None, "waiting_for_approval")])
async def test_nothing_changes_without_approval(
    change: Call,
    answer: str | None,
    status: str,
    spinup: Spinup,
    registrar: DemoRegistrar,
    host: DemoHost,
    user: User,
) -> None:
    registrar.owned["old.dev"] = ("ns1.old.example",)
    await host.create_zone("ready.dev")
    before = state(registrar, host)
    user.answer = answer
    assert (await change(spinup)).status == status
    assert state(registrar, host) == before
    assert len(user.pages) == 1


async def test_price_limit(registrar: DemoRegistrar, spinup: Spinup, user: User) -> None:
    with pytest.raises(SpinupError, match="above the limit"):
        await spinup.register_domain("my-site.io")
    assert not user.pages and not registrar.owned


async def test_price_change_needs_new_approval(
    registrar: DemoRegistrar, spinup: Spinup, user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    user.answer = None
    await spinup.register_domain(DOMAIN)
    user.click("approve")
    monkeypatch.setitem(PRICES, "dev", "30.00")
    assert (await spinup.register_domain(DOMAIN)).status == "waiting_for_approval"
    assert "$30.00" in user.pages[-1] and not registrar.owned


async def test_check_domains(spinup: Spinup, registrar: DemoRegistrar, monkeypatch: pytest.MonkeyPatch) -> None:
    offers = await spinup.check_domains(["Free.dev", "example.com", "free.dev", "odd.unknown"])
    assert [(o.domain, o.status) for o in offers] == [
        ("free.dev", "available"),
        ("example.com", "taken"),
        ("odd.unknown", "no_answer"),
    ]
    monkeypatch.setattr(registrar, "_quote", lambda d: Quote(d, True, premium=True, price_per_year=Decimal(9)))
    assert (await spinup.check_domains(["gold.dev"]))[0].status == "premium"
    with pytest.raises(SpinupError, match="premium"):
        await spinup.register_domain("gold.dev")


async def test_failed_dns_does_not_hide_the_purchase(
    spinup: Spinup, registrar: DemoRegistrar, host: DemoHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(domain: str) -> None:
        raise SpinupError("Cloudflare: no permission")

    with monkeypatch.context() as patch:
        patch.setattr(host, "create_zone", fail)
        result = await spinup.register_domain(DOMAIN)
    assert result.status == "incomplete" and [s.ok for s in result.steps] == [True, False]
    assert "connect_domain" in result.message
    assert (await spinup.connect_domain(DOMAIN)).status == "done"
    assert registrar.owned[DOMAIN] == CLOUDFLARE_NS


async def test_connect_shows_what_is_replaced(spinup: Spinup, registrar: DemoRegistrar, user: User) -> None:
    registrar.owned[DOMAIN] = ("ns1.old.example",)
    await spinup.connect_domain(DOMAIN)
    assert "ns1.old.example" in user.pages[0]
    assert (await spinup.connect_domain(DOMAIN)).message.endswith("already points to Cloudflare (zone: active).")
    assert len(user.pages) == 1


async def test_deploy_can_be_repeated(spinup: Spinup, host: DemoHost) -> None:
    zone = await host.create_zone(DOMAIN)
    await deploy(spinup)
    assert (await deploy(spinup)).status == "done"
    assert len(await host.records(zone)) == 1


async def test_deploy_leaves_other_things_alone(spinup: Spinup, host: DemoHost) -> None:
    zone = await host.create_zone(DOMAIN)
    host.dns[zone.id] = [DnsRecord("A", DOMAIN, "192.0.2.1")]
    result = await deploy(spinup)
    assert result.status == "incomplete" and "already points to 192.0.2.1" in result.steps[-1].detail
    assert host.dns[zone.id] == [DnsRecord("A", DOMAIN, "192.0.2.1")]
    with pytest.raises(SpinupError, match="already exists for octocat/site"):
        await deploy(spinup, repo="https://github.com/octocat/other")


async def test_same_project_name_is_not_the_same_site(spinup: Spinup, host: DemoHost, user: User) -> None:
    host.projects["a-b-com"] = Project("a-b-com", "a-b-com.pages.example", "octocat/site", ("a-b.com",))
    assert (await spinup.teardown("a.b.com")).message.startswith("Nothing to delete")
    assert (await spinup.get_status("a.b.com")).deployment == "none"
    assert "a-b-com" in host.projects and not user.pages


async def test_teardown_warns_about_everything_affected(spinup: Spinup, host: DemoHost, user: User) -> None:
    zone = await host.create_zone(DOMAIN)
    host.dns[zone.id].append(DnsRecord("MX", DOMAIN, "mail.example"))
    host.projects["my-site-dev"] = Project("my-site-dev", "x.pages.example", None, (DOMAIN, "shop.example"))
    assert (await spinup.teardown(DOMAIN)).status == "done"
    assert "shop.example" in user.pages[0] and "MX my-site.dev (mail.example)" in user.pages[0]
    assert "Email for this domain" in user.pages[0]


@pytest.mark.parametrize("domain", ["", "localhost", "a/../b.com", "a.com?x=1", "-a.com", "a..com", "ä.com", "a.com/x"])
async def test_bad_domains(domain: str, spinup: Spinup) -> None:
    with pytest.raises(SpinupError, match="not a valid domain"):
        await spinup.get_status(domain)


@pytest.mark.parametrize(
    "repo", ["", "site", "https://evil.example/a/b", "a/b/c", "a/..", "a/b?x", "git@github.com:a/b"]
)
async def test_bad_repos(repo: str, spinup: Spinup) -> None:
    with pytest.raises(SpinupError, match="not a GitHub repository"):
        await deploy(spinup, repo=repo)


@pytest.mark.parametrize("command", ["build\u202e", "build\nhidden", "build" + " " * 200 + "hidden"])
async def test_build_command_cannot_be_disguised(command: str, spinup: Spinup, host: DemoHost, user: User) -> None:
    await host.create_zone(DOMAIN)
    with pytest.raises(SpinupError, match="visible characters"):
        await spinup.deploy_repo(DOMAIN, REPO, "main", command, "dist")
    assert not user.pages


@pytest.mark.parametrize("change", [{"branch": "dev"}, {"build_command": "make"}, {"output_dir": "public"}], ids=str)
async def test_changed_settings_are_not_silently_ignored(
    change: dict[str, str], spinup: Spinup, host: DemoHost, user: User
) -> None:
    await host.create_zone(DOMAIN)
    settings = {"branch": "main", "build_command": "npm run build", "output_dir": "dist"}
    await spinup.deploy_repo(DOMAIN, REPO, **settings)
    with pytest.raises(SpinupError, match="already set up with"):
        await spinup.deploy_repo(DOMAIN, REPO, **{**settings, **change})
    assert len(user.pages) == 1


async def test_deploy_does_not_join_another_site(spinup: Spinup, host: DemoHost, user: User) -> None:
    await host.create_zone("a-b.com")
    await host.create_zone("a.b.com")
    await deploy(spinup, "a-b.com")
    with pytest.raises(SpinupError, match=r"already serves a-b\.com"):
        await deploy(spinup, "a.b.com")
    assert host.projects["a-b-com"].domains == ("a-b.com",) and len(user.pages) == 1


@pytest.mark.parametrize("bought", [True, False])
async def test_broken_connection_during_purchase(
    bought: bool, spinup: Spinup, registrar: DemoRegistrar, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = registrar.register

    async def breaks(domain: str, cost: Decimal) -> None:
        if bought:
            await order(domain, cost)
        raise OutcomeUnknown("the change may have happened")

    monkeypatch.setattr(registrar, "register", breaks)
    if bought:
        assert (await spinup.register_domain(DOMAIN)).status == "done"
        assert registrar.owned[DOMAIN] == CLOUDFLARE_NS
        with pytest.raises(SpinupError, match="Call connect_domain"):
            await spinup.register_domain(DOMAIN)
    else:
        with pytest.raises(OutcomeUnknown):
            await spinup.register_domain(DOMAIN)


async def test_failed_lookup_does_not_hide_an_unknown_purchase(
    spinup: Spinup, registrar: DemoRegistrar, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def breaks(domain: str, cost: Decimal) -> None:
        async def unreachable(domains: list[str]) -> None:
            raise SpinupError("Could not reach Porkbun.")

        monkeypatch.setattr(registrar, "quote", unreachable)
        raise OutcomeUnknown("the change may have happened")

    monkeypatch.setattr(registrar, "register", breaks)
    with pytest.raises(OutcomeUnknown, match="may have happened"):
        await spinup.register_domain(DOMAIN)


async def test_teardown_shows_every_record(spinup: Spinup, host: DemoHost, user: User) -> None:
    zone = await host.create_zone(DOMAIN)
    for number in range(30):
        await host.add_cname(zone, f"host{number}.{DOMAIN}", "target.example")
    await spinup.teardown(DOMAIN)
    assert all(f"host{number}.{DOMAIN}" in user.pages[0] for number in range(30))
