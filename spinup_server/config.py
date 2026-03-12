from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

KEYS_PATH = Path(__file__).parent.parent / "keys.env"


@dataclass
class SpinupConfig:
    cloudflare_email: str = ""
    cloudflare_global_api_key: str = ""
    cloudflare_api_token: str = ""
    cloudflare_account_id: str = ""
    porkbun_api_key: str = ""
    porkbun_secret_key: str = ""
    umami_script_url: str = ""
    umami_website_id: str = ""


def load_config() -> SpinupConfig:
    if not KEYS_PATH.exists():
        raise FileNotFoundError(f"keys.env not found at {KEYS_PATH}")

    values: dict[str, str] = {}
    for line in KEYS_PATH.read_text().splitlines():
        line = line.strip()
        if line and "=" in line and not line.startswith("#"):
            k, _, v = line.partition("=")
            values[k.strip()] = v.strip()

    return SpinupConfig(
        cloudflare_email=values.get("CLOUDFLARE_EMAIL", ""),
        cloudflare_global_api_key=values.get("CLOUDFLARE_GLOBAL_API_KEY", ""),
        cloudflare_api_token=values.get("CLOUDFLARE_API_TOKEN", ""),
        cloudflare_account_id=values.get("CLOUDFLARE_ACCOUNT_ID", ""),
        porkbun_api_key=values.get("PORKBUN_API_KEY", ""),
        porkbun_secret_key=values.get("PORKBUN_SECRET_KEY", ""),
        umami_script_url=values.get("UMAMI_SCRIPT_URL", ""),
        umami_website_id=values.get("UMAMI_WEBSITE_ID", ""),
    )
