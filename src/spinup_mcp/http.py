"""One JSON request, with errors that are safe to show."""

from typing import Any

import httpx

from .errors import OutcomeUnknown, SpinupError


async def send(
    client: httpx.AsyncClient, provider: str, method: str, path: str, **kwargs: Any
) -> tuple[int, dict[str, Any]]:
    """Returns status and body. Connection errors on reads are plain errors; on writes the outcome is unknown."""
    try:
        response = await client.request(method, path, **kwargs)
    except httpx.ConnectError:
        raise SpinupError(f"Could not reach {provider}.") from None
    except httpx.TransportError:
        if method == "GET":
            raise SpinupError(f"{provider} did not answer.") from None
        raise OutcomeUnknown(f"The connection to {provider} broke, so the change may have happened.") from None
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise SpinupError(f"{provider} sent an unreadable answer (HTTP {response.status_code}).")
    return response.status_code, body
