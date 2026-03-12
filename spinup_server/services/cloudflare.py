from __future__ import annotations

import httpx

BASE = "https://api.cloudflare.com/client/v4"


async def _request(method: str, path: str, api_token: str, account_id: str, json: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.request(method, f"{BASE}{path}", headers=headers, json=json)
        data = r.json()
    if not data.get("success"):
        errors = ", ".join(e.get("message", "") for e in data.get("errors", []))
        raise RuntimeError(f"Cloudflare error ({path}): {errors or data}")
    return data


async def create_zone(domain: str, api_token: str, account_id: str) -> dict:
    data = await _request("POST", "/zones", api_token, account_id, json={
        "name": domain,
        "account": {"id": account_id},
        "type": "full",
    })
    result = data["result"]
    return {"zone_id": result["id"], "nameservers": result["name_servers"]}


async def get_zone(domain: str, api_token: str, account_id: str) -> dict | None:
    data = await _request("GET", f"/zones?name={domain}", api_token, account_id)
    zones = data.get("result", [])
    if not zones:
        return None
    z = zones[0]
    return {"zone_id": z["id"], "status": z["status"], "nameservers": z["name_servers"]}


async def create_pages_project_direct(project_name: str, api_token: str, account_id: str) -> dict:
    """Create a Pages project for direct upload (no Git source)."""
    data = await _request("POST", f"/accounts/{account_id}/pages/projects", api_token, account_id, json={
        "name": project_name,
        "production_branch": "main",
    })
    result = data["result"]
    return {"project_name": result["name"], "subdomain": f"{result['name']}.pages.dev"}


async def create_pages_project(project_name: str, repo_url: str, api_token: str, account_id: str, production_branch: str = "main") -> dict:
    parts = repo_url.replace("https://github.com/", "").replace("http://github.com/", "").rstrip("/").split("/")
    owner, repo = parts[0], parts[1].removesuffix(".git")

    data = await _request("POST", f"/accounts/{account_id}/pages/projects", api_token, account_id, json={
        "name": project_name,
        "production_branch": production_branch,
        "source": {
            "type": "github",
            "config": {
                "owner": owner,
                "repo_name": repo,
                "production_branch": production_branch,
                "deployments_enabled": True,
            },
        },
    })
    result = data["result"]
    return {"project_name": result["name"], "subdomain": f"{result['name']}.pages.dev"}


async def add_custom_domain(project_name: str, domain: str, api_token: str, account_id: str) -> None:
    await _request("POST", f"/accounts/{account_id}/pages/projects/{project_name}/domains", api_token, account_id, json={"name": domain})


async def add_dns_record(zone_id: str, record_type: str, name: str, content: str, api_token: str, account_id: str, proxied: bool = True) -> None:
    await _request("POST", f"/zones/{zone_id}/dns_records", api_token, account_id, json={
        "type": record_type, "name": name, "content": content, "proxied": proxied,
    })


async def get_deployment_status(project_name: str, api_token: str, account_id: str) -> dict:
    data = await _request("GET", f"/accounts/{account_id}/pages/projects/{project_name}/deployments", api_token, account_id)
    deployments = data.get("result", [])
    if not deployments:
        return {"stage": "no_deployments", "url": None}
    latest = deployments[0]
    return {
        "stage": (latest.get("latest_stage") or {}).get("name", "unknown"),
        "url": latest.get("url"),
    }


async def delete_zone(domain: str, api_token: str, account_id: str) -> None:
    zone = await get_zone(domain, api_token, account_id)
    if zone:
        await _request("DELETE", f"/zones/{zone['zone_id']}", api_token, account_id)


async def delete_pages_project(project_name: str, api_token: str, account_id: str) -> None:
    await _request("DELETE", f"/accounts/{account_id}/pages/projects/{project_name}", api_token, account_id)


# ── Global API Key bootstrap (used once to create a scoped token) ──────────────

def _global_headers(email: str, global_api_key: str) -> dict:
    return {"X-Auth-Email": email, "X-Auth-Key": global_api_key, "Content-Type": "application/json"}


async def _global_request(method: str, path: str, email: str, global_api_key: str, json: dict | None = None) -> dict:
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        r = await client.request(method, f"{BASE}{path}", headers=_global_headers(email, global_api_key), json=json)
        data = r.json()
    if not data.get("success"):
        errors = ", ".join(e.get("message", "") for e in data.get("errors", []))
        raise RuntimeError(f"Cloudflare error ({path}): {errors or data}")
    return data


async def get_accounts(email: str, global_api_key: str) -> list[dict]:
    data = await _global_request("GET", "/accounts?per_page=5", email, global_api_key)
    return data.get("result", [])


async def get_permission_groups(email: str, global_api_key: str) -> dict[str, str]:
    """Returns a {name: id} map of all available permission groups."""
    data = await _global_request("GET", "/user/tokens/permission_groups", email, global_api_key)
    return {g["name"]: g["id"] for g in data.get("result", [])}


async def create_scoped_token(account_id: str, email: str, global_api_key: str) -> str:
    """Creates a Spinup-scoped API token with Zone+DNS+Pages permissions and returns its value."""
    groups = await get_permission_groups(email, global_api_key)

    def ids(*names: str) -> list[dict]:
        found = [{"id": groups[n]} for n in names if n in groups]
        missing = [n for n in names if n not in groups]
        if missing:
            raise RuntimeError(f"Permission group(s) not found: {missing}. Available: {sorted(groups)[:20]}")
        return found

    # Zone-level policy (scope: com.cloudflare.api.account.zone):
    #   - "Zone Write"  → required to create/manage zones (POST /zones needs this on zone.*)
    #   - "DNS Write"   → required to manage DNS records
    # Pages is account-scoped so it goes in a separate policy.
    zone_policy = {
        "effect": "allow",
        "resources": {"com.cloudflare.api.account.zone.*": "*"},
        "permission_groups": ids("Zone Read", "Zone Write", "DNS Write"),
    }
    # Account-level policy (scope: com.cloudflare.api.account):
    #   - "Pages Write" → create/deploy Cloudflare Pages projects
    account_policy = {
        "effect": "allow",
        "resources": {f"com.cloudflare.api.account.{account_id}": "*"},
        "permission_groups": ids("Pages Write"),
    }

    data = await _global_request("POST", "/user/tokens", email, global_api_key, json={
        "name": "Spinup",
        "policies": [zone_policy, account_policy],
    })
    return data["result"]["value"]
