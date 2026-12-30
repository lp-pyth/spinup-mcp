"""The workflow. Reading is free; every change first passes the approval gate."""

from collections.abc import Awaitable
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from .approval import Action, ApprovalGate, Decision
from .errors import OutcomeUnknown, SpinupError
from .names import parse_branch, parse_domain, parse_repo, parse_setting, project_name
from .providers import DnsRecord, Host, Project, Quote, Registrar, Zone

MAX_DOMAINS = 25  # Porkbun's limit for one call


class DomainOffer(BaseModel):
    domain: str
    status: Literal["available", "taken", "premium", "already_yours", "no_answer"]
    price_usd: Decimal | None = None
    renewal_usd_per_year: Decimal | None = None


class Step(BaseModel):
    name: str
    ok: bool
    detail: str


class Result(BaseModel):
    status: Literal["done", "incomplete", "waiting_for_approval", "declined"]
    message: str
    steps: list[Step] = []


class SiteStatus(BaseModel):
    domain: str
    live: bool
    dns: str
    nameservers: list[str]
    deployment: str
    preview_url: str | None = None
    repo: str | None = None


class Spinup:
    def __init__(self, registrar: Registrar, host: Host, gate: ApprovalGate, max_price: Decimal) -> None:
        self._registrar = registrar
        self._host = host
        self._gate = gate
        self._max_price = max_price

    async def check_domains(self, domains: list[str]) -> list[DomainOffer]:
        names = list(dict.fromkeys(parse_domain(domain) for domain in domains))
        if not 1 <= len(names) <= MAX_DOMAINS:
            raise SpinupError(f"Pass 1 to {MAX_DOMAINS} domains.")
        return [_offer(quote) for quote in await self._registrar.quote(names)]

    async def register_domain(self, domain: str) -> Result:
        domain = parse_domain(domain)
        [quote] = await self._registrar.quote([domain])
        total = quote.total
        offer = _offer(quote)
        if offer.status == "already_yours":
            raise SpinupError(f"{domain} is already in the user's account. Call connect_domain to go on.")
        if offer.status != "available" or total is None:
            raise SpinupError(f"{domain} cannot be registered: {offer.status.replace('_', ' ')}.")
        if total > self._max_price:
            raise SpinupError(
                f"{domain} costs ${total:.2f}, above the limit of ${self._max_price:.2f}. "
                "Only the user can raise SPINUP_MAX_PRICE_USD."
            )
        renewal = f"${quote.renewal_per_year:.2f} a year" if quote.renewal_per_year else "unknown"
        action = Action(
            title=f"Buy {domain}?",
            details=(
                ("Price", f"${total:.2f} for {quote.years} year{'s' if quote.years > 1 else ''}"),
                ("Renewal", renewal),
                ("Paid from", "your Porkbun credit"),
                ("Then", "DNS is moved to your Cloudflare account"),
            ),
            button=f"Buy for ${total:.2f}",
            warning="Registrations cannot be refunded through Spinup. By buying you accept Porkbun's terms.",
        )
        if stop := await self._stop(action):
            return stop
        await self._buy(domain, total)
        steps = [Step(name="Register domain", ok=True, detail=f"{domain} for ${total:.2f}")]
        await _run(steps, "Connect to Cloudflare", self._connect(domain, await self._try_zone(domain)))
        return _finish(steps, "The domain is registered.", "The domain is registered. Call connect_domain to finish.")

    async def connect_domain(self, domain: str) -> Result:
        domain = parse_domain(domain)
        zone = await self._host.zone(domain)
        current = await self._registrar.nameservers(domain)
        if zone and set(zone.nameservers) == set(current):
            return Result(status="done", message=f"{domain} already points to Cloudflare (zone: {zone.status}).")
        action = Action(
            title=f"Move DNS of {domain} to Cloudflare?",
            details=(("Nameservers now", ", ".join(current) or "none"),),
            button="Move DNS",
            warning="Existing DNS records are not copied. A website or email that uses this domain today will stop "
            "working until its records exist at Cloudflare.",
        )
        if stop := await self._stop(action):
            return stop
        steps: list[Step] = []
        await _run(steps, "Connect to Cloudflare", self._connect(domain, zone))
        return _finish(steps, "DNS changes usually take minutes, sometimes hours. Check with get_status.")

    async def deploy_repo(self, domain: str, repo: str, branch: str, build_command: str, output_dir: str) -> Result:
        domain, (owner, name), branch = parse_domain(domain), parse_repo(repo), parse_branch(branch)
        build_command = parse_setting("build_command", build_command)
        output_dir = parse_setting("output_dir", output_dir)
        zone = await self._host.zone(domain)
        if not zone:
            raise SpinupError(f"{domain} is not on Cloudflare yet. Call connect_domain first.")
        project = await self._host.project(project_name(domain))
        if project and (project.repo or "").lower() != f"{owner}/{name}".lower():
            raise SpinupError(
                f"The Pages project {project.name} already exists for {project.repo or 'direct uploads'}. "
                "It was left as it is."
            )
        if project and project.domains and domain not in project.domains:
            raise SpinupError(f"The Pages project {project.name} already serves {', '.join(project.domains)}.")
        if project and (project.branch, project.build_command, project.output_dir) != (
            branch,
            build_command,
            output_dir,
        ):
            raise SpinupError(
                f"{project.name} is already set up with branch {project.branch!r}, build command "
                f"{project.build_command!r} and folder {project.output_dir!r}. Spinup does not change these: the user "
                "can do it in the Cloudflare dashboard."
            )
        action = Action(
            title=f"Publish {owner}/{name} at {domain}?",
            details=(
                ("Branch", f"{branch} (every push goes online)"),
                ("Build command", build_command or "none"),
                ("Published folder", output_dir or "the whole repository"),
            ),
            button="Publish",
            warning="Everyone can see the published files, even if the repository is private.",
        )
        if stop := await self._stop(action):
            return stop
        steps: list[Step] = []
        if not project:
            create = self._host.create_project(project_name(domain), owner, name, branch, build_command, output_dir)
            if not await _run(steps, "Create Pages project", _describe(create)):
                hint = (
                    "The project was not created, see the failed step. If Cloudflare cannot find the repository, "
                    "the user has to give it access: Workers & Pages > Create > Connect to Git."
                )
                return _finish(steps, "", hint)
            project = await self._host.project(project_name(domain))
        if not project:
            raise SpinupError("Cloudflare does not show the new project yet. Try again in a minute.")
        # In this order: a DNS record without the attached domain leads to error 522.
        if await _run(steps, "Attach domain", self._attach(project, domain)):
            await _run(steps, "Add DNS record", self._point(zone, project, domain))
        return _finish(steps, "The first build takes a few minutes. Check with get_status.")

    async def get_status(self, domain: str) -> SiteStatus:
        domain = parse_domain(domain)
        zone = await self._host.zone(domain)
        project = await self._own_project(domain)
        deployment = await self._host.latest_deployment(project) if project else None
        deployed = deployment is not None and (deployment.stage, deployment.status) == ("deploy", "success")
        return SiteStatus(
            domain=domain,
            live=deployed and zone is not None and zone.status == "active",
            dns=zone.status if zone else "not on Cloudflare",
            nameservers=list(zone.nameservers) if zone else [],
            deployment=f"{deployment.stage}: {deployment.status}" if deployment else "none",
            preview_url=deployment.url if deployment else None,
            repo=project.repo if project else None,
        )

    async def teardown(self, domain: str) -> Result:
        domain = parse_domain(domain)
        zone = await self._host.zone(domain)
        project = await self._own_project(domain)
        if not zone and not project:
            return Result(status="done", message=f"Nothing to delete for {domain}.")
        records = await self._host.records(zone) if zone else []
        others = [d for d in project.domains if d != domain] if project else []
        details = [("Pages project", project.name if project else "none")]
        if others:
            details.append(("Also goes offline", ", ".join(others)))
        details.append(("DNS records deleted", _summary(records)))
        action = Action(
            title=f"Take {domain} offline?",
            details=tuple(details),
            button="Delete",
            warning="This cannot be undone. The domain itself stays registered."
            + (" Email for this domain will stop working." if any(r.type == "MX" for r in records) else ""),
        )
        if stop := await self._stop(action):
            return stop
        steps: list[Step] = []
        if project:
            for attached in project.domains:  # Cloudflare refuses to delete a project that still has domains
                await _run(steps, f"Detach {attached}", _done(self._host.detach_domain(project, attached)))
            await _run(steps, "Delete Pages project", _done(self._host.delete_project(project)))
        if zone:
            await _run(steps, "Delete DNS zone", _done(self._host.delete_zone(zone)))
        return _finish(steps, f"{domain} is offline.")

    async def _stop(self, action: Action) -> Result | None:
        """None if the user approved, otherwise the result to return."""
        decision = await self._gate.ask(action)
        if decision is Decision.APPROVED:
            return None
        if decision is Decision.DECLINED:
            return Result(status="declined", message="The user declined. Do not try again unless they ask for it.")
        return Result(
            status="waiting_for_approval",
            message="A page in the user's browser asks for approval. Tell them, then call this tool again with "
            "the same arguments. It waits for the click, so repeat this until you get another answer.",
        )

    async def _buy(self, domain: str, total: Decimal) -> None:
        """If the connection breaks during the order, looks up whether the domain was bought."""
        try:
            await self._registrar.register(domain, total)
        except OutcomeUnknown as unknown:
            try:
                [quote] = await self._registrar.quote([domain])
            except SpinupError:
                raise unknown from None  # the failed lookup must not hide that money may have been spent
            if not quote.owned:
                raise

    async def _own_project(self, domain: str) -> Project | None:
        project = await self._host.project(project_name(domain))
        return project if project and domain in project.domains else None

    async def _try_zone(self, domain: str) -> Zone | None:
        try:
            return await self._host.zone(domain)
        except SpinupError:
            return None  # creating the zone will report the problem

    async def _connect(self, domain: str, zone: Zone | None) -> str:
        zone = zone or await self._host.create_zone(domain)
        await self._registrar.set_nameservers(domain, zone.nameservers)
        return f"nameservers: {', '.join(zone.nameservers)}"

    async def _attach(self, project: Project, domain: str) -> str:
        if domain not in project.domains:
            await self._host.attach_domain(project, domain)
        return f"{domain} -> {project.name}"

    async def _point(self, zone: Zone, project: Project, domain: str) -> str:
        records = await self._host.records(zone)
        existing = [r for r in records if r.name == domain and r.type in {"A", "AAAA", "CNAME"}]
        if any(r.content != project.host for r in existing):
            raise SpinupError(f"{domain} already points to {existing[0].content}. Spinup does not overwrite records.")
        if not existing:
            await self._host.add_cname(zone, domain, project.host)
        return f"CNAME {domain} -> {project.host}"


def _summary(records: list[DnsRecord]) -> str:
    """All of them, because the user approves deleting all of them."""
    return ", ".join(f"{record.type} {record.name} ({record.content[:60]})" for record in records) or "none"


def _offer(quote: Quote) -> DomainOffer:
    status: Literal["available", "taken", "premium", "already_yours", "no_answer"]
    if quote.owned:
        status = "already_yours"
    elif quote.available is None:
        status = "no_answer"
    elif not quote.available:
        status = "taken"
    else:
        status = "premium" if quote.premium else "available"
    prices = status == "available"
    return DomainOffer(
        domain=quote.domain,
        status=status,
        price_usd=quote.total if prices else None,
        renewal_usd_per_year=quote.renewal_per_year if prices else None,
    )


async def _run(steps: list[Step], name: str, work: Awaitable[str]) -> bool:
    """Records how a step went, so that a failure halfway never hides what was already done."""
    try:
        steps.append(Step(name=name, ok=True, detail=await work))
    except SpinupError as error:
        steps.append(Step(name=name, ok=False, detail=str(error)))
    return steps[-1].ok


async def _done(work: Awaitable[None]) -> str:
    await work
    return "done"


async def _describe(work: Awaitable[Project]) -> str:
    return f"https://{(await work).host}"


def _finish(
    steps: list[Step], message: str, hint: str = "Some steps failed. It is safe to call the tool again."
) -> Result:
    if all(step.ok for step in steps):
        return Result(status="done", message=message, steps=steps)
    return Result(status="incomplete", message=hint, steps=steps)
