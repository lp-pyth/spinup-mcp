"""The MCP server: six tools over stdio."""

import argparse
import functools
from collections.abc import Awaitable, Callable
from importlib.metadata import version

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .approval import ApprovalGate
from .cloudflare import Cloudflare
from .config import load_max_price, load_settings
from .demo import DemoHost, DemoRegistrar
from .errors import SpinupError
from .porkbun import Porkbun
from .service import DomainOffer, Result, SiteStatus, Spinup

INSTRUCTIONS = """\
Spinup puts a GitHub repository online at its own domain. Usual order: check_domains, register_domain (or
connect_domain for a domain the user already has at Porkbun), deploy_repo, get_status.
Tools that change something open a page in the user's browser, where only the user can approve. If a tool returns
waiting_for_approval, tell the user and call it again with the same arguments. Each call waits for the click, so keep
calling until the answer is something else; the page stays open for 10 minutes. API keys are set in the MCP client's
configuration; never ask for them in the chat."""

READ = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True)


def connect() -> Spinup:
    settings = load_settings()
    return Spinup(
        Porkbun(settings.porkbun_api_key, settings.porkbun_secret_key),
        Cloudflare(settings.cloudflare_api_token, settings.cloudflare_account_id),
        ApprovalGate(),
        load_max_price(),
    )


def connect_demo(gate: ApprovalGate | None = None) -> Spinup:
    return Spinup(DemoRegistrar(), DemoHost(), gate or ApprovalGate(), load_max_price())


def _readable_errors[**P, R](tool: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    @functools.wraps(tool)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await tool(*args, **kwargs)
        except SpinupError as error:
            raise ToolError(str(error)) from None

    return wrapper


def create_server(connect: Callable[[], Spinup]) -> MCPServer:
    server = MCPServer("spinup", instructions=INSTRUCTIONS, version=version("spinup-mcp"), log_level="WARNING")
    spinup = functools.cache(connect)  # on first use, so that missing keys become a readable tool error

    @server.tool(annotations=READ)
    @_readable_errors
    async def check_domains(domains: list[str]) -> list[DomainOffer]:
        """Check up to 25 domains at once. "no_answer" means the registry did not reply, so try again."""
        return await spinup().check_domains(domains)

    @server.tool(annotations=WRITE)
    @_readable_errors
    async def register_domain(domain: str) -> Result:
        """Buy a domain and move its DNS to Cloudflare. The user approves the price in their browser."""
        return await spinup().register_domain(domain)

    @server.tool(annotations=WRITE)
    @_readable_errors
    async def connect_domain(domain: str) -> Result:
        """Move the DNS of a domain the user already has at Porkbun to Cloudflare. Needs approval."""
        return await spinup().connect_domain(domain)

    @server.tool(annotations=WRITE)
    @_readable_errors
    async def deploy_repo(
        domain: str, repo: str, branch: str = "main", build_command: str = "", output_dir: str = ""
    ) -> Result:
        """Publish a GitHub repository at a connected domain with Cloudflare Pages. Needs approval.

        Set build_command and output_dir for sites that are built, e.g. "npm run build" and "dist".
        """
        return await spinup().deploy_repo(domain, repo, branch, build_command, output_dir)

    @server.tool(annotations=READ)
    @_readable_errors
    async def get_status(domain: str) -> SiteStatus:
        """Show DNS and the latest deployment of a domain."""
        return await spinup().get_status(domain)

    @server.tool(annotations=WRITE)
    @_readable_errors
    async def teardown(domain: str) -> Result:
        """Delete the Pages project and DNS zone of a domain. The registration stays. Needs approval."""
        return await spinup().teardown(domain)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(prog="spinup-mcp", description="MCP server for putting GitHub repos online.")
    parser.add_argument("--demo", action="store_true", help="use imaginary providers: no keys, no costs")
    args = parser.parse_args()
    create_server(connect_demo if args.demo else connect).run()


if __name__ == "__main__":
    main()
