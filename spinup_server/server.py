"""Spinup MCP Server — register domains, deploy sites, all from your AI editor."""

from __future__ import annotations

import logging
logging.getLogger("mcp").setLevel(logging.CRITICAL)
logging.getLogger("httpx").setLevel(logging.CRITICAL)

from mcp.server.fastmcp import FastMCP, Context

from spinup_server.config import load_config, SpinupConfig
from spinup_server import tools

mcp = FastMCP("spinup")

_config: SpinupConfig | None = None


def _get_config() -> SpinupConfig:
    global _config
    if _config is None:
        _config = load_config()
    return _config


@mcp.tool()
async def check_domain(domain: str) -> str:
    """Check if a single domain is available for registration and get its price."""
    return await tools.check_domain(domain, _get_config())


@mcp.tool()
async def find_domain(ctx: Context, names: list[str]) -> str:
    """Check name variations across .com .io .ai .dev .co — pass 2 names max (e.g. ['spinup', 'getspinup']). Porkbun enforces a rate limit so each check takes ~2s. Results take up to 20s — do not abort."""
    return await tools.find_domain(names, _get_config(), ctx)


@mcp.tool()
async def register_domain(domain: str, years: int = 1) -> str:
    """Register a domain via Porkbun, create Cloudflare zone, and set nameservers.
    Opens a browser window for the user to confirm before charging."""
    return await tools.register_domain(domain, _get_config(), years)


@mcp.tool()
async def create_zone(domain: str) -> str:
    """Create a Cloudflare DNS zone for a domain and return the assigned nameservers."""
    return await tools.create_zone(domain, _get_config())


@mcp.tool()
async def deploy_repo(domain: str, repo_url: str, production_branch: str = "main") -> str:
    """Deploy a GitHub repository to Cloudflare Pages with a custom domain."""
    return await tools.deploy_repo(domain, repo_url, _get_config(), production_branch)


@mcp.tool()
async def setup_analytics(domain: str) -> str:
    """Get the Umami analytics snippet to inject into a deployed site."""
    return await tools.setup_analytics(domain, _get_config())


@mcp.tool()
async def get_status(domain: str) -> str:
    """Check deployment and DNS propagation status for a domain."""
    return await tools.get_status(domain, _get_config())


@mcp.tool()
async def teardown(domain: str) -> str:
    """Remove Cloudflare zone and Pages project for a domain.
    Opens a browser window for the user to confirm before deleting."""
    return await tools.teardown(domain, _get_config())


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
