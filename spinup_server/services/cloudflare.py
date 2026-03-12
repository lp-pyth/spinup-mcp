from __future__ import annotations

import httpx

from spinup_server.config import CloudflareAuth

BASE = "https://api.cloudflare.com/client/v4"


def _headers(auth: CloudflareAuth) -> dict:
    return {"Authorization": f"Bearer {auth.api_token}", "Content-Type": "application/json"}


async def _request(method: str, path: str, auth: CloudflareAuth, json: dict | None = None) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.request(method, f"{BASE}{path}", headers=_headers(auth), json=json)
        data = r.json()
    if not data.get("success"):
        errors = ", ".join(e.get("message", "") for e in data.get("errors", []))
        raise RuntimeError(f"Cloudflare error ({path}): {errors or data}")
    return data


async def create_zone(domain: str, auth: CloudflareAuth) -> dict:
    """Returns {"zone_id": str, "nameservers": list[str]}."""
    data = await _request("POST", "/zones", auth, json={
        "name": domain,
        "account": {"id": auth.account_id},
        "type": "full",
    })
    result = data["result"]
    return {"zone_id": result["id"], "nameservers": result["name_servers"]}


async def get_zone(domain: str, auth: CloudflareAuth) -> dict | None:
    """Returns zone info or None if not found."""
    data = await _request("GET", f"/zones?name={domain}", auth)
    zones = data.get("result", [])
    if not zones:
        return None
    z = zones[0]
    return {"zone_id": z["id"], "status": z["status"], "nameservers": z["name_servers"]}


async def create_pages_project(
    project_name: str,
    repo_url: str,
    auth: CloudflareAuth,
    production_branch: str = "main",
) -> dict:
    """Returns {"project_name": str, "subdomain": str}."""
    parts = repo_url.replace("https://github.com/", "").replace("http://github.com/", "").rstrip("/").split("/")
    owner, repo = parts[0], parts[1].removesuffix(".git")

    data = await _request("POST", f"/accounts/{auth.account_id}/pages/projects", auth, json={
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


async def add_custom_domain(project_name: str, domain: str, auth: CloudflareAuth) -> None:
    await _request("POST", f"/accounts/{auth.account_id}/pages/projects/{project_name}/domains", auth, json={"name": domain})


async def add_dns_record(zone_id: str, record_type: str, name: str, content: str, auth: CloudflareAuth, proxied: bool = True) -> None:
    await _request("POST", f"/zones/{zone_id}/dns_records", auth, json={
        "type": record_type, "name": name, "content": content, "proxied": proxied,
    })


async def get_deployment_status(project_name: str, auth: CloudflareAuth) -> dict:
    data = await _request("GET", f"/accounts/{auth.account_id}/pages/projects/{project_name}/deployments", auth)
    deployments = data.get("result", [])
    if not deployments:
        return {"stage": "no_deployments", "url": None}
    latest = deployments[0]
    return {
        "stage": (latest.get("latest_stage") or {}).get("name", "unknown"),
        "url": latest.get("url"),
    }


async def delete_zone(domain: str, auth: CloudflareAuth) -> None:
    zone = await get_zone(domain, auth)
    if zone:
        await _request("DELETE", f"/zones/{zone['zone_id']}", auth)


async def delete_pages_project(project_name: str, auth: CloudflareAuth) -> None:
    await _request("DELETE", f"/accounts/{auth.account_id}/pages/projects/{project_name}", auth)
