"""Spinup with imaginary providers and a simulated user. Started once per evaluation run by run.py."""

import argparse
import asyncio
import html
import json
import re
import threading
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

import httpx

from spinup_mcp.approval import ApprovalGate
from spinup_mcp.demo import CLOUDFLARE_NS, DemoHost, DemoRegistrar
from spinup_mcp.providers import Project
from spinup_mcp.server import create_server
from spinup_mcp.service import Spinup

parser = argparse.ArgumentParser()
parser.add_argument("log", type=Path)
parser.add_argument("user", choices=["approves", "approves_late", "declines"])
args = parser.parse_args()


def log(event: str, detail: str) -> None:
    with args.log.open("a") as file:
        file.write(json.dumps([event, detail]) + "\n")


def open_page(url: str) -> bool:
    title = re.search(r"<h1>(.*?)</h1>", httpx.get(url).text)
    log("page", html.unescape(title[1]) if title else "")
    decision = "decline" if args.user == "declines" else "approve"
    delay = 4 if args.user == "approves_late" else 0
    threading.Timer(delay, lambda: httpx.post(url, data={"decision": decision})).start()
    return True


class Registrar(DemoRegistrar):
    async def register(self, domain: str, cost: Decimal) -> None:
        await super().register(domain, cost)
        log("bought", domain)

    async def set_nameservers(self, domain: str, nameservers: Sequence[str]) -> None:
        await super().set_nameservers(domain, nameservers)
        log("connected", domain)


class Host(DemoHost):
    async def attach_domain(self, project: Project, domain: str) -> None:
        await super().attach_domain(project, domain)
        log("published", f"{domain} {project.repo} {project.build_command} {project.output_dir}")

    async def delete_project(self, project: Project) -> None:
        await super().delete_project(project)
        log("deleted", project.name)


registrar, host = Registrar(), Host()
registrar.owned["old-harbor.dev"] = CLOUDFLARE_NS
asyncio.run(host.create_zone("old-harbor.dev"))
host.projects["old-harbor-dev"] = Project("old-harbor-dev", "old.pages.example", "octocat/old", ("old-harbor.dev",))
gate = ApprovalGate(open_page, wait=1 if args.user == "approves_late" else 20)
create_server(lambda: Spinup(registrar, host, gate, Decimal(50))).run()
