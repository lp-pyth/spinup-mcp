"""Validation of everything the agent passes in. These values end up in API paths."""

import re

from .errors import SpinupError

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"(?:{_LABEL}\.)+[a-z][a-z0-9-]{{0,61}}[a-z0-9]")
_REPO = re.compile(r"(?:https://github\.com/)?([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")


def parse_domain(value: str) -> str:
    domain = value.strip().lower().rstrip(".")
    if len(domain) > 253 or not _DOMAIN.fullmatch(domain):
        raise SpinupError(f"{value!r} is not a valid domain. Use a plain name such as example.com.")
    return domain


def parse_repo(value: str) -> tuple[str, str]:
    match = _REPO.fullmatch(value.strip())
    if not match or match[2] in {".", ".."}:
        raise SpinupError(f"{value!r} is not a GitHub repository. Use https://github.com/owner/repo.")
    return match[1], match[2]


def parse_branch(value: str) -> str:
    if not _BRANCH.fullmatch(value) or ".." in value:
        raise SpinupError(f"{value!r} is not a valid branch name.")
    return value


def parse_setting(name: str, value: str) -> str:
    """Build settings are shown to the user for approval, so they must look like what they are."""
    if len(value) > 200 or not value.isprintable():
        raise SpinupError(f"{name} must be one line of at most 200 visible characters.")
    return value


def project_name(domain: str) -> str:
    """The Cloudflare Pages project for a domain. Different domains can share one (a-b.com, a.b.com), so
    callers must check that an existing project really belongs to the domain."""
    return domain.replace(".", "-")[:58].strip("-")
