"""Spinup MCP Server — register domains, deploy sites, all from your AI editor."""

from __future__ import annotations

import logging
logging.getLogger("mcp").setLevel(logging.CRITICAL)
logging.getLogger("httpx").setLevel(logging.CRITICAL)

from mcp.server.fastmcp import FastMCP, Context

from spinup_server.config import SpinupConfig, load_config
from spinup_server import tools

mcp = FastMCP("spinup")

def _get_config() -> SpinupConfig:
    return load_config()


@mcp.tool()
async def list_cloudflare_permission_groups(email: str, global_api_key: str) -> str:
    """List all Cloudflare permission group names (diagnostic tool for token setup)."""
    from spinup_server.services.cloudflare import get_permission_groups
    groups = await get_permission_groups(email, global_api_key)
    return "\n".join(sorted(groups.keys()))


@mcp.tool()
async def setup_cloudflare(email: str, global_api_key: str) -> str:
    """Bootstrap Cloudflare using your email + Global API Key. Creates a scoped token and saves it to keys.env automatically. Find your Global API Key at dash.cloudflare.com/profile/api-tokens under 'Global API Key'."""
    return await tools.setup_cloudflare(email, global_api_key)


@mcp.tool()
async def list_domains() -> str:
    """List all domains registered in your Porkbun account with their status and expiry dates."""
    return await tools.list_domains(_get_config())


@mcp.tool()
async def check_domain(domain: str) -> str:
    """Check if a single domain is available for registration and get its price."""
    return await tools.check_domain(domain, _get_config())


@mcp.tool()
async def find_domain(ctx: Context, names: list[str]) -> str:
    """Check name variations across .com .io .ai .dev .co — pass 2 names max (e.g. ['spinup', 'getspinup']). Porkbun enforces a rate limit so each check takes ~2s. Results take up to 20s — do not abort."""
    return await tools.find_domain(names, _get_config(), ctx)


@mcp.tool()
async def register_domain(domain: str, confirm: bool = False) -> str:
    """Register a domain via Porkbun, then create a Cloudflare zone and set nameservers.
    First call without confirm=True to show the price. Only proceeds with the purchase when confirm=True — always show the user the price and ask before setting confirm=True."""
    return await tools.register_domain(domain, _get_config(), confirm)


@mcp.tool()
async def create_zone(domain: str) -> str:
    """Create a Cloudflare DNS zone for a domain and return the assigned nameservers."""
    return await tools.create_zone(domain, _get_config())


@mcp.tool()
async def deploy_static(domain: str, directory: str) -> str:
    """Deploy a local static folder to Cloudflare Pages (no GitHub needed) and attach it to the domain.
    Uses wrangler under the hood for the direct upload. Pass the absolute path to the directory."""
    return await tools.deploy_static(domain, directory, _get_config())


@mcp.tool()
async def deploy_repo(domain: str, repo_url: str, production_branch: str = "main") -> str:
    """Deploy a GitHub repository to Cloudflare Pages with a custom domain."""
    return await tools.deploy_repo(domain, repo_url, _get_config(), production_branch)


@mcp.tool()
async def setup_analytics_infra() -> str:
    """Step 1: Create the Cloudflare D1 analytics database and apply the schema. Fast (~5s).
    After this completes, run deploy_tracking_worker to deploy the worker itself."""
    return await tools.setup_analytics_infra(_get_config())


@mcp.tool()
async def deploy_tracking_worker(tracking_hostname: str = "") -> str:
    """Step 2: Deploy the tracking worker to Cloudflare Workers (~25s).
    Pass tracking_hostname (e.g. 'track.getspinup.xyz') to serve on your own domain.
    Run setup_analytics_infra first if this is a fresh setup."""
    return await tools.deploy_tracking_worker(_get_config(), tracking_hostname)


@mcp.tool()
async def get_analytics(project: str, period: str = "7d") -> str:
    """Fetch analytics stats for a landing page project from D1.
    project: the trackingProjectId from config.ts (e.g. 'privatepdf').
    period: '1d', '7d', '30d', or '90d'."""
    return await tools.get_analytics(project, _get_config(), period)


@mcp.tool()
async def get_status(domain: str) -> str:
    """Check deployment and DNS propagation status for a domain."""
    return await tools.get_status(domain, _get_config())


@mcp.tool()
async def teardown(domain: str, confirm: bool = False) -> str:
    """Remove Cloudflare zone and Pages project for a domain.
    First call without confirm=True to show what will be deleted. Only deletes when confirm=True — always ask the user before setting confirm=True."""
    return await tools.teardown(domain, _get_config(), confirm)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
