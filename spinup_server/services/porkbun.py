from __future__ import annotations

import httpx

from spinup_server.config import PorkbunAuth

BASE = "https://api.porkbun.com/api/json/v3"


def _auth_body(auth: PorkbunAuth) -> dict:
    return {"apikey": auth.api_key, "secretapikey": auth.secret_key}


async def _post(path: str, auth: PorkbunAuth, extra: dict | None = None) -> dict:
    body = _auth_body(auth)
    if extra:
        body.update(extra)
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{BASE}{path}", json=body)
        data = r.json()
    if data.get("status") != "SUCCESS":
        raise RuntimeError(f"Porkbun error ({path}): {data.get('message', data)}")
    return data


async def check_availability(domain: str, auth: PorkbunAuth) -> dict:
    """Returns {"available": bool, "price": str|None}."""
    try:
        pricing = await _post("/pricing/get", auth)
        tld = ".".join(domain.split(".")[1:])
        tld_price = pricing.get("pricing", {}).get(tld, {})
        registration_price = tld_price.get("registration")
    except Exception:
        registration_price = None

    try:
        data = await _post(f"/domain/checkAvailability/{domain}", auth)
        available = data.get("avail") == "yes"
    except RuntimeError as e:
        if "not available" in str(e).lower():
            return {"available": False, "price": None}
        raise

    return {"available": available, "price": registration_price}


async def register_domain(domain: str, auth: PorkbunAuth, years: int = 1) -> dict:
    data = await _post(f"/domain/create/{domain}", auth, {"years": years})
    return {"success": True, "order_id": data.get("order_id")}


async def update_nameservers(domain: str, nameservers: list[str], auth: PorkbunAuth) -> None:
    await _post(f"/domain/updateNs/{domain}", auth, {"ns": nameservers})


async def get_nameservers(domain: str, auth: PorkbunAuth) -> list[str]:
    data = await _post(f"/domain/getNameServers/{domain}", auth)
    return data.get("ns", [])
