"""What Spinup needs from a registrar and a host. Implemented for real, and in memory for the demo."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class Quote:
    domain: str
    available: bool | None  # None: the registry gave no answer, which does not mean taken
    premium: bool = False
    price_per_year: Decimal | None = None
    renewal_per_year: Decimal | None = None
    years: int = 1
    owned: bool = False  # already in the user's account

    @property
    def total(self) -> Decimal | None:
        return None if self.price_per_year is None else self.price_per_year * self.years


@dataclass(frozen=True)
class Zone:
    id: str
    status: str
    nameservers: tuple[str, ...]


@dataclass(frozen=True)
class DnsRecord:
    type: str
    name: str
    content: str


@dataclass(frozen=True)
class Project:
    name: str
    host: str  # the free *.pages.dev address
    repo: str | None  # "owner/name", or None if not connected to Git
    domains: tuple[str, ...]
    branch: str = "main"
    build_command: str = ""
    output_dir: str = ""


@dataclass(frozen=True)
class Deployment:
    stage: str
    status: str
    url: str | None


class Registrar(Protocol):
    async def quote(self, domains: Sequence[str]) -> list[Quote]: ...
    async def register(self, domain: str, cost: Decimal) -> None: ...
    async def nameservers(self, domain: str) -> tuple[str, ...]: ...
    async def set_nameservers(self, domain: str, nameservers: Sequence[str]) -> None: ...


class Host(Protocol):
    async def zone(self, domain: str) -> Zone | None: ...
    async def create_zone(self, domain: str) -> Zone: ...
    async def delete_zone(self, zone: Zone) -> None: ...
    async def records(self, zone: Zone) -> list[DnsRecord]: ...
    async def add_cname(self, zone: Zone, name: str, target: str) -> None: ...
    async def project(self, name: str) -> Project | None: ...
    async def create_project(
        self, name: str, owner: str, repo: str, branch: str, build: str, output: str
    ) -> Project: ...
    async def attach_domain(self, project: Project, domain: str) -> None: ...
    async def detach_domain(self, project: Project, domain: str) -> None: ...
    async def delete_project(self, project: Project) -> None: ...
    async def latest_deployment(self, project: Project) -> Deployment | None: ...
