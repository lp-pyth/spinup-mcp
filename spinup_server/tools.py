from __future__ import annotations

from spinup_server.config import SpinupConfig, KEYS_PATH
from spinup_server.services import porkbun, cloudflare


def _update_keys_env(key: str, value: str) -> None:
    """Update or append a key=value line in keys.env."""
    text = KEYS_PATH.read_text()
    lines = text.splitlines()
    new_lines = []
    updated = False
    for line in lines:
        if line.startswith(f"{key}="):
            new_lines.append(f"{key}={value}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}={value}")
    KEYS_PATH.write_text("\n".join(new_lines) + "\n")


STANDARD_TLDS = [".com", ".io", ".dev", ".ai", ".org", ".xyz", ".app", ".net", ".eu"]  # Porkbun rate-limits checks; .ai ~$70/yr, skip


async def setup_cloudflare(email: str, global_api_key: str) -> str:
    """Use Global API Key to create a scoped token and auto-fill keys.env."""
    accounts = await cloudflare.get_accounts(email, global_api_key)
    if not accounts:
        return "No Cloudflare accounts found. Double-check your email and Global API Key."

    account = accounts[0]
    account_id = account["id"]
    account_name = account["name"]

    token = await cloudflare.create_scoped_token(account_id, email, global_api_key)

    _update_keys_env("CLOUDFLARE_API_TOKEN", token)
    _update_keys_env("CLOUDFLARE_ACCOUNT_ID", account_id)

    return (
        f"✓ Cloudflare configured!\n\n"
        f"  Account: {account_name}\n"
        f"  Account ID: {account_id}\n"
        f"  Scoped token: created and saved to keys.env\n\n"
        f"The MCP server config has been updated. You can now run create_zone for your domain."
    )


async def list_domains(c: SpinupConfig) -> str:
    domains = await porkbun.list_domains(c.porkbun_api_key, c.porkbun_secret_key)
    if not domains:
        return "No domains found in your Porkbun account."
    lines = [f"{len(domains)} domain(s) in your Porkbun account:\n"]
    for d in domains:
        status = d.get("status", "unknown")
        expires = d.get("expireDate", "?")[:10]
        lines.append(f"  {d['domain']}  —  {status}  (expires {expires})")
    return "\n".join(lines)


async def check_domain(domain: str, c: SpinupConfig) -> str:
    result = await porkbun.check_availability(domain, c.porkbun_api_key, c.porkbun_secret_key)
    if result["available"]:
        price = result["price"] or "unknown"
        return f'Domain "{domain}" is available! Price: {price} USD/year'
    return f'Domain "{domain}" is not available.'


async def find_domain(names: list[str], c: SpinupConfig, ctx: object | None = None) -> str:
    """Check multiple name variations across all standard TLDs sequentially."""
    import asyncio

    def clean(n: str) -> str:
        return n.lower().strip().rstrip(".").split(".")[0]

    clean_names = [clean(n) for n in names if n.strip()]
    combos = [(name, tld) for name in clean_names for tld in STANDARD_TLDS]
    total = len(combos)

    available: list[tuple[str, str | None]] = []
    taken: list[str] = []

    for i, (name, tld) in enumerate(combos):
        domain = f"{name}{tld}"

        if ctx and hasattr(ctx, "report_progress"):
            await ctx.report_progress(i, total, f"Checking {domain}...")  # type: ignore

        try:
            result = await porkbun.check_availability(domain, c.porkbun_api_key, c.porkbun_secret_key)
            if result["available"]:
                available.append((domain, result.get("price")))
            else:
                taken.append(domain)
        except Exception:
            taken.append(domain)

        if i < total - 1:
            await asyncio.sleep(2)  # Porkbun rate limit: stay safe with 2s between calls

    if not available:
        return "No available domains found for any of those names. Suggest different names and I'll check again."

    lines = ["Available:\n"]
    for domain, price in available:
        lines.append(f"  ✓  {domain}  —  ${price}/yr" if price else f"  ✓  {domain}")

    lines.append(f"\n({len(taken)} taken)")
    lines.append("\nWhich one do you want to register, or shall I check more names?")
    return "\n".join(lines)


async def register_domain(domain: str, c: SpinupConfig, confirm: bool = False) -> str:
    avail = await porkbun.check_availability(domain, c.porkbun_api_key, c.porkbun_secret_key)
    if not avail["available"]:
        return f'Domain "{domain}" is not available for registration.'

    price_str = avail["price"] or "unknown"
    price_cents = avail["price_cents"]
    min_duration = avail.get("min_duration", 1)
    total = f"${float(price_str) * min_duration:.2f}" if avail["price"] else "unknown"

    if not confirm:
        return (
            f'Ready to register "{domain}".\n\n'
            f'  Price:   ${price_str}/yr\n'
            f'  Duration: {min_duration} year(s)\n'
            f'  Total:   {total} — charged to your Porkbun account\n\n'
            f'Reply "yes" to confirm, or "no" to cancel.'
        )

    await porkbun.register_domain(domain, c.porkbun_api_key, c.porkbun_secret_key, price_cents or 0)

    lines = [f'✓ Domain "{domain}" registered!']

    if c.cloudflare_api_token and c.cloudflare_account_id:
        try:
            zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
            if not zone:
                created = await cloudflare.create_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
                zone = {"zone_id": created["zone_id"], "status": "pending", "nameservers": created["nameservers"]}
            await porkbun.update_nameservers(domain, zone["nameservers"], c.porkbun_api_key, c.porkbun_secret_key)
            ns = ", ".join(zone["nameservers"])
            lines.append(f'✓ Cloudflare zone created (ID: {zone["zone_id"]})')
            lines.append(f'✓ Nameservers set to: {ns}')
            lines.append('\nDNS propagation may take 5-30 minutes. Use get_status to check.')
        except Exception as e:
            lines.append(f'\nCloudflare setup failed: {e}')
            lines.append('Domain is registered. Add Cloudflare keys to keys.env and run create_zone manually.')
    else:
        lines.append('\nNo Cloudflare keys configured — domain registered but DNS not set up.')
        lines.append('Add CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID to keys.env, then run create_zone.')

    return "\n".join(lines)


async def create_zone(domain: str, c: SpinupConfig) -> str:
    existing = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    if existing:
        zone = existing
    else:
        zone = await cloudflare.create_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)

    ns = zone["nameservers"]
    lines = [
        f'✓ Cloudflare zone ready for "{domain}"',
        f'  Zone ID: {zone["zone_id"]}',
        f'  Nameservers: {", ".join(ns)}',
    ]

    if c.porkbun_api_key and c.porkbun_secret_key:
        try:
            await porkbun.update_nameservers(domain, ns, c.porkbun_api_key, c.porkbun_secret_key)
            lines.append("✓ Porkbun nameservers updated — DNS propagation takes 5-30 min")
        except Exception as e:
            lines.append(f"✗ Porkbun nameserver update failed: {e}")
    else:
        lines.append(f'  → Set these nameservers manually in your registrar')

    return "\n".join(lines)


async def deploy_static(domain: str, directory: str, c: SpinupConfig) -> str:
    """Deploy a local static directory to Cloudflare Pages via wrangler, then attach the custom domain."""
    import asyncio
    from pathlib import Path

    dir_path = Path(directory).expanduser().resolve()
    if not dir_path.is_dir():
        return f"Directory not found: {dir_path}"

    project_name = domain.replace(".", "-")

    # Create project if it doesn't exist
    try:
        project = await cloudflare.create_pages_project_direct(project_name, c.cloudflare_api_token, c.cloudflare_account_id)
        subdomain = project["subdomain"]
    except Exception as e:
        if "already exists" in str(e).lower() or "taken" in str(e).lower():
            subdomain = f"{project_name}.pages.dev"
        else:
            return f"Failed to create Pages project: {e}"

    # Deploy via wrangler
    env = {
        **__import__("os").environ,
        "CLOUDFLARE_API_TOKEN": c.cloudflare_api_token,
        "CLOUDFLARE_ACCOUNT_ID": c.cloudflare_account_id,
    }
    proc = await asyncio.create_subprocess_exec(
        "npx", "--yes", "wrangler", "pages", "deploy", str(dir_path),
        "--project-name", project_name, "--branch", "main",
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
    output = (stdout + stderr).decode()

    if proc.returncode != 0:
        return f"wrangler deploy failed:\n{output}"

    lines = [
        f"✓ Deployed to https://{subdomain}",
        f"  Project: {project_name}",
    ]

    # Attach custom domain and add CNAME
    zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    if zone:
        # 1. Add domain to Pages project
        try:
            await cloudflare.add_custom_domain(project_name, domain, c.cloudflare_api_token, c.cloudflare_account_id)
            lines.append(f"✓ Custom domain {domain} attached to Pages project")
        except Exception as e:
            if "already" in str(e).lower():
                lines.append(f"✓ Custom domain {domain} already attached to Pages project")
            else:
                lines.append(f"✗ Custom domain attachment failed: {e}")

        # 2. Add CNAME record so the domain actually resolves to Pages
        try:
            await cloudflare.add_dns_record(
                zone["zone_id"], "CNAME", domain, f"{project_name}.pages.dev",
                c.cloudflare_api_token, c.cloudflare_account_id
            )
            lines.append(f"✓ CNAME record added: {domain} → {project_name}.pages.dev")
        except Exception as e:
            if "already exists" in str(e).lower():
                lines.append(f"✓ CNAME record already exists")
            else:
                lines.append(f"✗ CNAME record failed: {e}")

        lines.append(f"  Live at: https://{domain} (SSL provisioning may take a few minutes)")
    else:
        lines.append(f"  No Cloudflare zone found for {domain} — run create_zone first")

    return "\n".join(lines)


async def deploy_repo(domain: str, repo_url: str, c: SpinupConfig, production_branch: str = "main") -> str:
    project_name = domain.replace(".", "-")
    project = await cloudflare.create_pages_project(
        project_name, repo_url, c.cloudflare_api_token, c.cloudflare_account_id, production_branch
    )

    lines = [
        f'Cloudflare Pages project created: {project["project_name"]}',
        f'Pages subdomain: https://{project["subdomain"]}',
    ]

    zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    if zone:
        try:
            await cloudflare.add_dns_record(
                zone["zone_id"], "CNAME", domain, project["subdomain"],
                c.cloudflare_api_token, c.cloudflare_account_id
            )
            lines.append(f"CNAME record added for {domain}")
        except Exception:
            lines.append(f"CNAME record may already exist for {domain}")
        try:
            await cloudflare.add_custom_domain(project_name, domain, c.cloudflare_api_token, c.cloudflare_account_id)
            lines.append(f"Custom domain {domain} added to Pages project")
        except Exception:
            lines.append(f"Custom domain {domain} may already be linked")
    else:
        lines.append(f"No Cloudflare zone found for {domain} — run create_zone first")

    lines.append("\nDeployment will start automatically from GitHub. Use get_status to monitor.")
    return "\n".join(lines)


async def setup_analytics(domain: str, c: SpinupConfig) -> str:
    if not c.umami_script_url:
        return (
            "No analytics configured. Add UMAMI_SCRIPT_URL to your keys.env file to enable it."
        )
    snippet = f'<script defer src="{c.umami_script_url}" data-website-id="{c.umami_website_id}"></script>'
    return (
        f"Analytics snippet for {domain}:\n\n"
        f"{snippet}\n\n"
        "Add this to the <head> of your site."
    )


async def get_status(domain: str, c: SpinupConfig) -> str:
    project_name = domain.replace(".", "-")
    lines = [f"Status for {domain}:", ""]

    try:
        zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
        if zone:
            lines.append(f'Cloudflare Zone: {zone["status"]} (ID: {zone["zone_id"]})')
            lines.append(f'Nameservers: {", ".join(zone["nameservers"])}')
        else:
            lines.append("Cloudflare Zone: not found")
    except Exception:
        lines.append("Cloudflare Zone: error checking")

    try:
        dep = await cloudflare.get_deployment_status(project_name, c.cloudflare_api_token, c.cloudflare_account_id)
        lines.append(f'Pages Deployment: {dep["stage"]}')
        if dep["url"]:
            lines.append(f'Preview URL: {dep["url"]}')
    except Exception:
        lines.append("Pages Deployment: no project found")

    try:
        ns = await porkbun.get_nameservers(domain, c.porkbun_api_key, c.porkbun_secret_key)
        lines.append(f"Porkbun Nameservers: {', '.join(ns) if ns else 'unknown'}")
    except Exception:
        lines.append("Porkbun: domain not found or not managed here")

    return "\n".join(lines)


async def teardown(domain: str, c: SpinupConfig, confirm: bool = False) -> str:
    if not confirm:
        return (
            f'This will permanently delete the Cloudflare zone and Pages project for "{domain}".\n\n'
            f'Reply "yes" to confirm teardown, or "no" to cancel.'
        )


    project_name = domain.replace(".", "-")
    errors: list[str] = []

    try:
        await cloudflare.delete_pages_project(project_name, c.cloudflare_api_token, c.cloudflare_account_id)
    except Exception as e:
        errors.append(f"Pages project: {e}")

    try:
        await cloudflare.delete_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    except Exception as e:
        errors.append(f"Zone: {e}")

    if errors:
        return (
            "Teardown completed with errors:\n"
            + "\n".join(errors)
            + "\n\nNote: Domain registration at Porkbun cannot be reversed via API."
        )
    return (
        f'Teardown complete for "{domain}". Zone and Pages project deleted.\n\n'
        "Note: Domain registration at Porkbun cannot be reversed via API."
    )
