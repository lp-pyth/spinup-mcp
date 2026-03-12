from __future__ import annotations

import httpx

BASE = "https://api.porkbun.com/api/json/v3"


async def _post(path: str, api_key: str, secret_key: str, extra: dict | None = None) -> dict:
    body = {"apikey": api_key, "secretapikey": secret_key}
    if extra:
        body.update(extra)
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        r = await client.post(f"{BASE}{path}", json=body)

    if not r.content:
        raise RuntimeError(f"Porkbun error ({path}): empty response (HTTP {r.status_code})")
    try:
        data = r.json()
    except Exception:
        raise RuntimeError(f"Porkbun error ({path}): non-JSON response (HTTP {r.status_code}): {r.text[:200]}")

    if data.get("status") != "SUCCESS":
        raise RuntimeError(f"Porkbun error ({path}): {data.get('message', data)}")
    return data


async def check_availability(domain: str, api_key: str, secret_key: str) -> dict:
    """Returns {"available": bool, "price": str|None, "price_cents": int|None, "min_duration": int}."""
    data = await _post(f"/domain/checkDomain/{domain}", api_key, secret_key)
    response = data.get("response", {})
    available = response.get("avail") == "yes"
    price = response.get("price") or response.get("regularPrice")
    min_duration = int(response.get("minDuration") or 1)
    price_cents = int(float(price) * 100 * min_duration) if price else None
    return {"available": available, "price": price, "price_cents": price_cents, "min_duration": min_duration}


async def register_domain(domain: str, api_key: str, secret_key: str, price_cents: int) -> dict:
    """Register a domain. price_cents = price_per_year_in_cents × min_duration."""
    data = await _post(f"/domain/create/{domain}", api_key, secret_key, {
        "cost": price_cents,
        "agreeToTerms": "yes",
    })
    return {"success": True, "order_id": data.get("orderId")}


async def update_nameservers(domain: str, nameservers: list[str], api_key: str, secret_key: str) -> None:
    await _post(f"/domain/updateNs/{domain}", api_key, secret_key, {"ns": nameservers})


async def get_nameservers(domain: str, api_key: str, secret_key: str) -> list[str]:
    data = await _post(f"/domain/getNameServers/{domain}", api_key, secret_key)
    return data.get("ns", [])


async def list_domains(api_key: str, secret_key: str) -> list[dict]:
    data = await _post("/domain/listAll", api_key, secret_key, {"start": "0"})
    return data.get("domains", [])
