from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


CONFIG_DIR = Path.home() / ".spinup"
CONFIG_PATH = CONFIG_DIR / "config.json"


@dataclass
class PorkbunAuth:
    api_key: str
    secret_key: str


@dataclass
class CloudflareAuth:
    api_token: str
    account_id: str


@dataclass
class AnalyticsConfig:
    provider: str = "umami"
    script_url: str = ""
    website_id: str = ""


@dataclass
class SpinupConfig:
    cloudflare: CloudflareAuth
    porkbun: PorkbunAuth
    analytics: AnalyticsConfig | None = None


def load_config() -> SpinupConfig:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"No config found at {CONFIG_PATH}. "
            "Create it with your Cloudflare and Porkbun API keys."
        )
    raw = json.loads(CONFIG_PATH.read_text())
    cf = raw["cloudflare"]
    pb = raw["porkbun"]
    analytics = None
    if "analytics" in raw:
        a = raw["analytics"]
        analytics = AnalyticsConfig(
            provider=a.get("provider", "umami"),
            script_url=a.get("script_url", ""),
            website_id=a.get("website_id", ""),
        )
    return SpinupConfig(
        cloudflare=CloudflareAuth(api_token=cf["api_token"], account_id=cf["account_id"]),
        porkbun=PorkbunAuth(api_key=pb["api_key"], secret_key=pb["secret_key"]),
        analytics=analytics,
    )


def save_config(config: SpinupConfig) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    data: dict = {
        "cloudflare": {"api_token": config.cloudflare.api_token, "account_id": config.cloudflare.account_id},
        "porkbun": {"api_key": config.porkbun.api_key, "secret_key": config.porkbun.secret_key},
    }
    if config.analytics:
        data["analytics"] = {
            "provider": config.analytics.provider,
            "script_url": config.analytics.script_url,
            "website_id": config.analytics.website_id,
        }
    CONFIG_PATH.write_text(json.dumps(data, indent=2))
