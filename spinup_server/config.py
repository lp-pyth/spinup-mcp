from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

KEYS_PATH = Path(__file__).parent.parent / "keys.env"


@dataclass
class SpinupConfig:
    cloudflare_api_token: str
    cloudflare_account_id: str
    porkbun_api_key: str
    porkbun_secret_key: str
    umami_script_url: str = ""
    umami_website_id: str = ""


def load_config() -> SpinupConfig:
    if not KEYS_PATH.exists():
        raise FileNotFoundError(f"keys.env not found at {KEYS_PATH}")

    keys: dict[str, str] = {}
    for line in KEYS_PATH.read_text().splitlines():
        line = line.strip()
        if line and "=" in line:
            k, _, v = line.partition("=")
            keys[k.strip()] = v.strip()

    missing = [k for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "PORKBUN_API_KEY", "PORKBUN_SECRET_KEY") if not keys.get(k)]
    if missing:
        raise ValueError(f"Missing values in keys.env: {', '.join(missing)}")

    return SpinupConfig(
        cloudflare_api_token=keys["CLOUDFLARE_API_TOKEN"],
        cloudflare_account_id=keys["CLOUDFLARE_ACCOUNT_ID"],
        porkbun_api_key=keys["PORKBUN_API_KEY"],
        porkbun_secret_key=keys["PORKBUN_SECRET_KEY"],
        umami_script_url=keys.get("UMAMI_SCRIPT_URL", ""),
        umami_website_id=keys.get("UMAMI_WEBSITE_ID", ""),
    )
