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
