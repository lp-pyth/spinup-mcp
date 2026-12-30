"""DNS zones and Pages projects through the Cloudflare API v4 (https://developers.cloudflare.com/api/)."""

import itertools
from typing import Any

import httpx

from .errors import SpinupError
from .http import send
from .providers import Deployment, DnsRecord, Project, Zone

BASE = "https://api.cloudflare.com/client/v4"
PAGE = 100


class Cloudflare:
    def __init__(self, api_token: str, account_id: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._account = account_id
        self._pages = f"/accounts/{account_id}/pages/projects"
        self._http = httpx.AsyncClient(
            base_url=BASE, headers={"Authorization": f"Bearer {api_token}"}, timeout=30, transport=transport
        )

    async def _call(self, method: str, path: str, *, missing_ok: bool = False, **kwargs: Any) -> Any:
        status, data = await send(self._http, "Cloudflare", method, path, **kwargs)
        if status == 404 and missing_ok:
            return None
        if not data.get("success"):
            errors = "; ".join(f"{e.get('message')} ({e.get('code')})" for e in data.get("errors") or [])
            raise SpinupError(f"Cloudflare: {errors or f'HTTP {status}'}")
        return data.get("result")

    async def zone(self, domain: str) -> Zone | None:
        zones = await self._call("GET", "/zones", params={"name": domain, "account.id": self._account})
        return _zone(zones[0]) if zones else None

    async def create_zone(self, domain: str) -> Zone:
        body = {"name": domain, "account": {"id": self._account}, "type": "full"}
        return _zone(await self._call("POST", "/zones", json=body))

    async def delete_zone(self, zone: Zone) -> None:
        await self._call("DELETE", f"/zones/{zone.id}")

    async def records(self, zone: Zone) -> list[DnsRecord]:
        records: list[DnsRecord] = []
        for page in itertools.count(1):
            params = {"per_page": PAGE, "page": page}
            found = await self._call("GET", f"/zones/{zone.id}/dns_records", params=params) or []
            records += [DnsRecord(r["type"], r["name"], r["content"]) for r in found]
            if len(found) < PAGE:
                break
        return records

    async def add_cname(self, zone: Zone, name: str, target: str) -> None:
        body = {"type": "CNAME", "name": name, "content": target, "proxied": True, "ttl": 1}
        await self._call("POST", f"/zones/{zone.id}/dns_records", json=body)

    async def project(self, name: str) -> Project | None:
        found = await self._call("GET", f"{self._pages}/{name}", missing_ok=True)
        return _project(found) if found else None

    async def create_project(self, name: str, owner: str, repo: str, branch: str, build: str, output: str) -> Project:
        source = {"owner": owner, "repo_name": repo, "production_branch": branch}
        body = {
            "name": name,
            "production_branch": branch,
            "build_config": {"build_command": build, "destination_dir": output},
            "source": {"type": "github", "config": source},
        }
        return _project(await self._call("POST", self._pages, json=body))

    async def attach_domain(self, project: Project, domain: str) -> None:
        await self._call("POST", f"{self._pages}/{project.name}/domains", json={"name": domain})

    async def detach_domain(self, project: Project, domain: str) -> None:
        await self._call("DELETE", f"{self._pages}/{project.name}/domains/{domain}")

    async def delete_project(self, project: Project) -> None:
        await self._call("DELETE", f"{self._pages}/{project.name}")

    async def latest_deployment(self, project: Project) -> Deployment | None:
        found = await self._call("GET", f"{self._pages}/{project.name}/deployments", params={"env": "production"})
        if not found:
            return None
        stage = found[0].get("latest_stage") or {}
        return Deployment(stage.get("name", "unknown"), stage.get("status", "unknown"), found[0].get("url"))


def _zone(data: dict[str, Any]) -> Zone:
    names = sorted(name.lower() for name in data.get("name_servers") or [])
    return Zone(data["id"], data.get("status", "unknown"), tuple(names))


def _project(data: dict[str, Any]) -> Project:
    host = data["subdomain"]
    config = (data.get("source") or {}).get("config") or {}
    repo = f"{config['owner']}/{config['repo_name']}" if config.get("owner") and config.get("repo_name") else None
    build = data.get("build_config") or {}
    return Project(
        data["name"],
        host,
        repo,
        tuple(d for d in data.get("domains") or [] if d != host),
        branch=data.get("production_branch") or "main",
        build_command=build.get("build_command") or "",
        output_dir=build.get("destination_dir") or "",
    )
