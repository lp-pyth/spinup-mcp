from collections.abc import Callable, Iterator
from decimal import Decimal

import httpx
import pytest

from spinup_mcp.approval import ApprovalGate
from spinup_mcp.demo import DemoHost, DemoRegistrar
from spinup_mcp.service import Spinup


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class User:
    """Stands in for the person at the browser: answers each approval page over HTTP and remembers it."""

    def __init__(self) -> None:
        self.answer: str | None = "approve"  # None: looks at the page and does nothing
        self.pages: list[str] = []
        self.urls: list[str] = []

    def open_page(self, url: str) -> bool:
        self.urls.append(url)
        self.pages.append(httpx.get(url).text)
        if self.answer:
            self.click(self.answer)
        return True

    def click(self, answer: str) -> httpx.Response:
        return httpx.post(self.urls[-1], data={"decision": answer})


@pytest.fixture
def user() -> User:
    return User()


@pytest.fixture
def make_gate(user: User) -> Iterator[Callable[..., ApprovalGate]]:
    gates: list[ApprovalGate] = []

    def make(**options: object) -> ApprovalGate:
        gates.append(ApprovalGate(**{"open_page": user.open_page, "wait": 0.2, **options}))  # type: ignore[arg-type]
        return gates[-1]

    yield make
    for gate in gates:
        gate.close()


@pytest.fixture
def registrar() -> DemoRegistrar:
    return DemoRegistrar()


@pytest.fixture
def host() -> DemoHost:
    return DemoHost()


@pytest.fixture
def spinup(registrar: DemoRegistrar, host: DemoHost, make_gate: Callable[..., ApprovalGate]) -> Spinup:
    return Spinup(registrar, host, make_gate(), Decimal(50))
