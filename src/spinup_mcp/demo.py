"""An imaginary registrar and host, kept in memory. Nothing is bought and nothing goes online."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from .errors import SpinupError
from .providers import Deployment, DnsRecord, Project, Quote, Zone

PRICES = {"com": "11.08", "dev": "12.87", "io": "51.80", "xyz": "2.04"}
TAKEN = {"example.com", "github.com", "google.com"}
CLOUDFLARE_NS = ("ada.ns.example", "bob.ns.example")


class DemoRegistrar:
    def __init__(self) -> None:
        self.owned: dict[str, tuple[str, ...]] = {}
        self.spent = Decimal(0)

    async def quote(self, domains: Sequence[str]) -> list[Quote]:
        return [self._quote(domain) for domain in domains]

    def _quote(self, domain: str) -> Quote:
        price = PRICES.get(domain.rsplit(".", 1)[-1])
        if price is None:
            return Quote(domain, available=None)
        free = domain not in TAKEN and domain not in self.owned
        owned = domain in self.owned
        return Quote(domain, free, price_per_year=Decimal(price), renewal_per_year=Decimal(price), owned=owned)

    async def register(self, domain: str, cost: Decimal) -> None:
        quote = self._quote(domain)
        if not quote.available or cost != quote.total:
            raise SpinupError("The registrar refused the order.")
        self.owned[domain] = ("ns1.registrar.example", "ns2.registrar.example")
        self.spent += cost

    async def nameservers(self, domain: str) -> tuple[str, ...]:
        if domain not in self.owned:
            raise SpinupError(f"{domain} is not in this account.")
        return self.owned[domain]

    async def set_nameservers(self, domain: str, nameservers: Sequence[str]) -> None:
        await self.nameservers(domain)
        self.owned[domain] = tuple(sorted(nameservers))


class DemoHost:
    def __init__(self) -> None:
        self.zones: dict[str, Zone] = {}
        self.dns: dict[str, list[DnsRecord]] = {}
        self.projects: dict[str, Project] = {}

    async def zone(self, domain: str) -> Zone | None:
        return self.zones.get(domain)

    async def create_zone(self, domain: str) -> Zone:
        self.zones[domain] = Zone(f"zone-{domain}", "active", CLOUDFLARE_NS)
        self.dns[f"zone-{domain}"] = []
        return self.zones[domain]

    async def delete_zone(self, zone: Zone) -> None:
        self.zones = {name: z for name, z in self.zones.items() if z.id != zone.id}
        del self.dns[zone.id]

    async def records(self, zone: Zone) -> list[DnsRecord]:
        return list(self.dns[zone.id])

    async def add_cname(self, zone: Zone, name: str, target: str) -> None:
        self.dns[zone.id].append(DnsRecord("CNAME", name, target))

    async def project(self, name: str) -> Project | None:
        return self.projects.get(name)

    async def create_project(self, name: str, owner: str, repo: str, branch: str, build: str, output: str) -> Project:
        self.projects[name] = Project(name, f"{name}.pages.example", f"{owner}/{repo}", (), branch, build, output)
        return self.projects[name]

    async def attach_domain(self, project: Project, domain: str) -> None:
        current = self.projects[project.name]
        self.projects[project.name] = replace(current, domains=(*current.domains, domain))

    async def detach_domain(self, project: Project, domain: str) -> None:
        current = self.projects[project.name]
        self.projects[project.name] = replace(current, domains=tuple(d for d in current.domains if d != domain))

    async def delete_project(self, project: Project) -> None:
        if self.projects[project.name].domains:
            raise SpinupError("Detach the custom domains first.")
        del self.projects[project.name]

    async def latest_deployment(self, project: Project) -> Deployment | None:
        return Deployment("deploy", "success", f"https://{project.host}")
