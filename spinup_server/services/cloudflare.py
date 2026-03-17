from __future__ import annotations

import httpx

BASE = "https://api.cloudflare.com/client/v4"


async def _request(method: str, path: str, api_token: str, account_id: str, json: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.request(method, f"{BASE}{path}", headers=headers, json=json)
        data = r.json()
    if not isinstance(data, dict):
        if r.status_code >= 400:
            raise RuntimeError(f"Cloudflare error ({path}): HTTP {r.status_code} — {data}")
        return {"success": True, "result": data}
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
    """Creates a Spinup-scoped API token with Zone+DNS+Pages+Workers+D1 permissions."""
    groups = await get_permission_groups(email, global_api_key)

    def ids(*names: str) -> list[dict]:
        # Silently skip any permission groups that don't exist in this account tier
        return [{"id": groups[n]} for n in names if n in groups]

    zone_policy = {
        "effect": "allow",
        "resources": {"com.cloudflare.api.account.zone.*": "*"},
        "permission_groups": ids("Zone Read", "Zone Write", "DNS Write"),
    }
    # Pages + Workers Scripts + D1 are all account-scoped
    account_policy = {
        "effect": "allow",
        "resources": {f"com.cloudflare.api.account.{account_id}": "*"},
        "permission_groups": ids("Pages Write", "Workers Scripts Write", "D1 Write"),
    }

    data = await _global_request("POST", "/user/tokens", email, global_api_key, json={
        "name": "Spinup",
        "policies": [zone_policy, account_policy],
    })
    return data["result"]["value"]


# ── D1 ────────────────────────────────────────────────────────

async def list_d1_databases(api_token: str, account_id: str) -> list[dict]:
    data = await _request("GET", f"/accounts/{account_id}/d1/database?per_page=100", api_token, account_id)
    return data.get("result", [])


async def create_d1_database(name: str, api_token: str, account_id: str) -> dict:
    data = await _request("POST", f"/accounts/{account_id}/d1/database", api_token, account_id, json={"name": name})
    return data["result"]


async def exec_d1_sql(database_id: str, sql: str, api_token: str, account_id: str) -> dict:
    """Execute DDL or multi-statement SQL (CREATE TABLE, etc.)."""
    data = await _request("POST", f"/accounts/{account_id}/d1/database/{database_id}/exec", api_token, account_id, json={"sql": sql})
    return data.get("result", {})


async def query_d1(database_id: str, sql: str, params: list, api_token: str, account_id: str) -> list[dict]:
    """Execute a SELECT query and return the rows."""
    data = await _request("POST", f"/accounts/{account_id}/d1/database/{database_id}/query", api_token, account_id, json={"sql": sql, "params": params})
    results = data.get("result", [])
    # D1 returns [{results: [...], ...}]
    if results and isinstance(results, list):
        return results[0].get("results", [])
    return []


# ── Workers ───────────────────────────────────────────────────

async def get_workers_subdomain(api_token: str, account_id: str) -> str:
    """Return the *.workers.dev subdomain for the account."""
    data = await _request("GET", f"/accounts/{account_id}/workers/subdomain", api_token, account_id)
    return data.get("result", {}).get("subdomain", "")


async def add_worker_domain(hostname: str, script_name: str, zone_id: str, api_token: str, account_id: str) -> dict:
    """Attach a custom hostname to a Worker script (Workers Custom Domains)."""
    data = await _request("PUT", f"/accounts/{account_id}/workers/domains", api_token, account_id, json={
        "hostname": hostname,
        "service": script_name,
        "environment": "production",
        "zone_id": zone_id,
    })
    return data.get("result", {})
