from __future__ import annotations

import httpx

BASE = "https://api.porkbun.com/api/json/v3"


async def _post(path: str, api_key: str, secret_key: str, extra: dict | None = None) -> dict:
    body = {"apikey": api_key, "secretapikey": secret_key}
    if extra:
        body.update(extra)
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{BASE}{path}", json=body)
        data = r.json()
    if data.get("status") != "SUCCESS":
        raise RuntimeError(f"Porkbun error ({path}): {data.get('message', data)}")
    return data


async def check_availability(domain: str, api_key: str, secret_key: str) -> dict:
    """Returns {"available": bool, "price": str|None}."""
    try:
        pricing = await _post("/pricing/get", api_key, secret_key)
        tld = ".".join(domain.split(".")[1:])
        registration_price = pricing.get("pricing", {}).get(tld, {}).get("registration")
    except Exception:
        registration_price = None

    try:
        data = await _post(f"/domain/checkAvailability/{domain}", api_key, secret_key)
        available = data.get("avail") == "yes"
    except RuntimeError as e:
        if "not available" in str(e).lower():
            return {"available": False, "price": None}
        raise

    return {"available": available, "price": registration_price}


async def register_domain(domain: str, api_key: str, secret_key: str, years: int = 1) -> dict:
    data = await _post(f"/domain/create/{domain}", api_key, secret_key, {"years": years})
    return {"success": True, "order_id": data.get("order_id")}


async def update_nameservers(domain: str, nameservers: list[str], api_key: str, secret_key: str) -> None:
    await _post(f"/domain/updateNs/{domain}", api_key, secret_key, {"ns": nameservers})


async def get_nameservers(domain: str, api_key: str, secret_key: str) -> list[str]:
    data = await _post(f"/domain/getNameServers/{domain}", api_key, secret_key)
    return data.get("ns", [])
