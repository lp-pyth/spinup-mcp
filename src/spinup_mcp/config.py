"""Settings, read from environment variables only: no key file to leak, no key in a tool argument."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .errors import SpinupError

KEYS = ("PORKBUN_API_KEY", "PORKBUN_SECRET_KEY", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID")


@dataclass(frozen=True)
class Settings:
    porkbun_api_key: str = field(repr=False)
    porkbun_secret_key: str = field(repr=False)
    cloudflare_api_token: str = field(repr=False)
    cloudflare_account_id: str = field(repr=False)


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    missing = [key for key in KEYS if not env.get(key)]
    if missing:
        raise SpinupError(
            f"Missing environment variables: {', '.join(missing)}. The user sets them in the MCP client's "
            "configuration. Never ask for keys in the chat."
        )
    return Settings(*(env[key] for key in KEYS))


def load_max_price(env: Mapping[str, str] = os.environ) -> Decimal:
    raw = env.get("SPINUP_MAX_PRICE_USD", "50")
    try:
        price = Decimal(raw)
    except InvalidOperation:
        price = Decimal(-1)
    if not price.is_finite() or price < 0:
        raise SpinupError("SPINUP_MAX_PRICE_USD must be a positive number.")
    return price
