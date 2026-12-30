"""Domain registration through the Porkbun API v3 (https://porkbun.com/api/json/v3/documentation)."""

import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import httpx

from .errors import OutcomeUnknown, SpinupError
from .http import send
from .providers import Quote

BASE = "https://api.porkbun.com/api/json/v3"


class Porkbun:
    def __init__(self, api_key: str, secret_key: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            base_url=BASE,
            headers={"X-API-Key": api_key, "X-Secret-API-Key": secret_key},
            timeout=30,
            transport=transport,
        )

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        if method == "GET":
            status, data = await send(self._http, "Porkbun", "GET", path)
        else:
            # The same key on the retry makes Porkbun replay its first answer, so nothing is bought twice.
            headers = {"Idempotency-Key": str(uuid.uuid4())}
            try:
                status, data = await send(self._http, "Porkbun", "POST", path, json=body or {}, headers=headers)
            except OutcomeUnknown:
                status, data = await send(self._http, "Porkbun", "POST", path, json=body or {}, headers=headers)
        if data.get("status") != "SUCCESS":
            code = data.get("code") or f"HTTP {status}"
            raise SpinupError(f"Porkbun: {data.get('message') or 'request failed'} ({code})")
        return data

    async def quote(self, domains: Sequence[str]) -> list[Quote]:
        data = await self._call("POST", "/domain/checkDomain", {"domains": list(domains)})
        answers = data.get("domains") or {}
        return [_quote(domain, answers.get(domain)) for domain in domains]

    async def register(self, domain: str, cost: Decimal) -> None:
        # Porkbun refuses the order unless the cost is exactly the current price.
        await self._call("POST", f"/domain/create/{domain}", {"cost": int(cost * 100), "agreeToTerms": "yes"})

    async def nameservers(self, domain: str) -> tuple[str, ...]:
        data = await self._call("GET", f"/domain/getNs/{domain}")
        return tuple(sorted(name.lower().rstrip(".") for name in data.get("ns") or []))

    async def set_nameservers(self, domain: str, nameservers: Sequence[str]) -> None:
        await self._call("POST", f"/domain/updateNs/{domain}", {"ns": list(nameservers)})


def _quote(domain: str, answer: dict[str, Any] | None) -> Quote:
    if not answer or answer.get("avail") not in {"yes", "no"}:
        return Quote(domain, available=None)
    renewal = ((answer.get("additional") or {}).get("renewal") or {}).get("price")
    return Quote(
        domain,
        available=answer["avail"] == "yes",
        premium=answer.get("premium") == "yes",
        price_per_year=Decimal(answer["price"]) if answer.get("price") else None,
        renewal_per_year=Decimal(renewal) if renewal else None,
        years=int(answer.get("minDuration") or 1),
        owned=answer.get("inYourAccount") is True,
    )
