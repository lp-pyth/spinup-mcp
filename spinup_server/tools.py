"""
All MCP tool implementations. Each function is pure logic —
registration with FastMCP happens in server.py.
"""

from __future__ import annotations

from spinup_server.config import SpinupConfig
from spinup_server.confirmation import request_confirmation
from spinup_server.services import porkbun, cloudflare


async def check_domain(domain: str, config: SpinupConfig) -> str:
    result = await porkbun.check_availability(domain, config.porkbun)
    if result["available"]:
        price = result["price"] or "unknown"
        return f'Domain "{domain}" is available! Price: {price} USD/year'
    return f'Domain "{domain}" is not available.'


async def register_domain(domain: str, config: SpinupConfig, years: int = 1) -> str:
    avail = await porkbun.check_availability(domain, config.porkbun)
    if not avail["available"]:
        return f'Domain "{domain}" is not available for registration.'

    confirmed = await request_confirmation(
        title="Register Domain",
        description=f'This will register "{domain}" for {years} year(s). The cost is charged to your Porkbun account.',
        details={
            "Domain": domain,
            "Price": f'{avail["price"] or "see Porkbun"} USD/year',
            "Years": str(years),
            "Charged to": "Your Porkbun account payment method",
        },
    )
    if not confirmed:
        return "Domain registration cancelled by user."

    zone = await cloudflare.get_zone(domain, config.cloudflare)
    if not zone:
        created = await cloudflare.create_zone(domain, config.cloudflare)
        zone = {"zone_id": created["zone_id"], "status": "pending", "nameservers": created["nameservers"]}

    await porkbun.register_domain(domain, config.porkbun, years)
    await porkbun.update_nameservers(domain, zone["nameservers"], config.porkbun)

    ns = ", ".join(zone["nameservers"])
    return (
        f'Domain "{domain}" registered successfully!\n'
        f'Cloudflare zone created (ID: {zone["zone_id"]})\n'
        f"Nameservers set to: {ns}\n\n"
        "DNS propagation may take 5-30 minutes. Use get_status to check."
    )


async def create_zone(domain: str, config: SpinupConfig) -> str:
    existing = await cloudflare.get_zone(domain, config.cloudflare)
    if existing:
        ns = ", ".join(existing["nameservers"])
        return (
            f'Zone already exists for "{domain}"\n'
            f'Zone ID: {existing["zone_id"]}\n'
            f'Status: {existing["status"]}\n'
            f"Nameservers: {ns}"
        )
    zone = await cloudflare.create_zone(domain, config.cloudflare)
    ns = ", ".join(zone["nameservers"])
    return (
        f'Cloudflare zone created for "{domain}"\n'
        f'Zone ID: {zone["zone_id"]}\n'
        f"Nameservers: {ns}\n\n"
        "Update your domain's nameservers to these values."
    )


async def deploy_repo(
    domain: str, repo_url: str, config: SpinupConfig, production_branch: str = "main"
) -> str:
    project_name = domain.replace(".", "-")
    project = await cloudflare.create_pages_project(
        project_name, repo_url, config.cloudflare, production_branch
    )

    lines = [
        f'Cloudflare Pages project created: {project["project_name"]}',
        f'Pages subdomain: https://{project["subdomain"]}',
    ]

    zone = await cloudflare.get_zone(domain, config.cloudflare)
    if zone:
        try:
            await cloudflare.add_dns_record(
                zone["zone_id"], "CNAME", domain, project["subdomain"], config.cloudflare
            )
            lines.append(f"CNAME record added for {domain}")
        except Exception:
            lines.append(f"CNAME record may already exist for {domain}")

        try:
            await cloudflare.add_custom_domain(project_name, domain, config.cloudflare)
            lines.append(f"Custom domain {domain} added to Pages project")
        except Exception:
            lines.append(f"Custom domain {domain} may already be linked")
    else:
        lines.append(f"No Cloudflare zone found for {domain} — run create_zone first")

    lines.append("\nDeployment will start automatically from GitHub. Use get_status to monitor.")
    return "\n".join(lines)


async def setup_analytics(domain: str, config: SpinupConfig) -> str:
    if not config.analytics or not config.analytics.script_url:
        return (
            "No analytics configuration found in ~/.spinup/config.json.\n\n"
            "To enable Umami analytics, add this to your config:\n"
            '  "analytics": {\n'
            '    "provider": "umami",\n'
            '    "script_url": "https://your-umami-instance.com/script.js",\n'
            '    "website_id": "your-website-id"\n'
            "  }"
        )
    snippet = f'<script defer src="{config.analytics.script_url}" data-website-id="{config.analytics.website_id}"></script>'
    return (
        f"Analytics snippet for {domain}:\n\n"
        f"{snippet}\n\n"
        "Add this to the <head> of your site."
    )


async def get_status(domain: str, config: SpinupConfig) -> str:
    project_name = domain.replace(".", "-")
    lines = [f"Status for {domain}:", ""]

    try:
        zone = await cloudflare.get_zone(domain, config.cloudflare)
        if zone:
            lines.append(f'Cloudflare Zone: {zone["status"]} (ID: {zone["zone_id"]})')
            lines.append(f'Nameservers: {", ".join(zone["nameservers"])}')
        else:
            lines.append("Cloudflare Zone: not found")
    except Exception:
        lines.append("Cloudflare Zone: error checking")

    try:
        dep = await cloudflare.get_deployment_status(project_name, config.cloudflare)
        lines.append(f'Pages Deployment: {dep["stage"]}')
        if dep["url"]:
            lines.append(f'Preview URL: {dep["url"]}')
    except Exception:
        lines.append("Pages Deployment: no project found")

    try:
        ns = await porkbun.get_nameservers(domain, config.porkbun)
        lines.append(f"Porkbun Nameservers: {', '.join(ns) if ns else 'unknown'}")
    except Exception:
        lines.append("Porkbun: domain not found or not managed here")

    return "\n".join(lines)


async def teardown(domain: str, config: SpinupConfig) -> str:
    confirmed = await request_confirmation(
        title="Tear Down",
        description=f'This will delete the Cloudflare zone and Pages project for "{domain}". This cannot be undone.',
        details={"Domain": domain, "Action": "Delete Cloudflare zone + Pages project"},
        confirm_label="Delete Everything",
    )
    if not confirmed:
        return "Teardown cancelled by user."

    project_name = domain.replace(".", "-")
    errors: list[str] = []

    try:
        await cloudflare.delete_pages_project(project_name, config.cloudflare)
    except Exception as e:
        errors.append(f"Pages project: {e}")

    try:
        await cloudflare.delete_zone(domain, config.cloudflare)
    except Exception as e:
        errors.append(f"Zone: {e}")

    if errors:
        return (
            f"Teardown completed with errors:\n"
            + "\n".join(errors)
            + "\n\nNote: Domain registration at Porkbun cannot be reversed via API."
        )
    return (
        f'Teardown complete for "{domain}". Zone and Pages project deleted.\n\n'
        "Note: Domain registration at Porkbun cannot be reversed via API."
    )
