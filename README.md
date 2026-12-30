# Spinup

An MCP server that lets an AI agent take a GitHub repository to a live site on its own domain: it finds and buys the domain (Porkbun), sets up DNS and deploys (Cloudflare Pages). **The agent does the work, and a person approves every change on a page the agent is not given access to.**

<img src="docs/approval.png" width="560" alt="Approval page asking to buy my-side-project.dev for $12.87, with price, renewal, payment source and the buttons Decline and Buy">

## Try it without keys or costs

Needs [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/lp-pyth/spinup-mcp && cd spinup-mcp
uv run demo.py             # plays the whole flow through a real MCP client
uv run demo.py --browser   # the same, but you click the approval pages yourself
```

The demo swaps the two providers for in-memory ones. Everything else is the real code.

## Why approval works this way

The first version had a `confirm=True` argument on its purchase tool. That protects nothing, because the model fills it in itself: a misread message or a prompt injection is enough to spend money. Now:

- The decision is a click on a local page. Its address contains a random token and never appears in a tool result.
- An approval counts once, for exactly the action shown. If the price changes, a new page opens.
- No browser, no answer or an expired page all mean that nothing happens.
- Purchases above `SPINUP_MAX_PRICE_USD` (default 50) are refused before anyone is asked.

```mermaid
sequenceDiagram
    participant A as Agent
    participant S as Spinup
    participant U as User's browser
    participant P as Porkbun / Cloudflare
    A->>S: register_domain("my-site.dev")
    S->>P: Price?
    S->>U: Opens page "Buy my-site.dev for $12.87?"
    alt Click within 45 seconds
        U->>S: Approve
        S->>P: Buy at exactly this price, then move DNS
        S->>A: done, with the result of each step
    else Later
        S->>A: waiting_for_approval
        A->>S: Same call again, picks up the decision
    end
```

## Tools

| Tool | What it does | Approval |
|---|---|---|
| `check_domains` | Availability and prices of up to 25 domains | |
| `register_domain` | Buys a domain and moves its DNS to Cloudflare | yes |
| `connect_domain` | Moves the DNS of a domain you already have at Porkbun | yes |
| `deploy_repo` | Publishes a GitHub repository, again on every push | yes |
| `get_status` | DNS and latest deployment | |
| `teardown` | Deletes the site and its DNS zone, keeps the registration | yes |

## Use it for real

You need credit and an API key at [Porkbun](https://porkbun.com/account/api), a [Cloudflare token](https://dash.cloudflare.com/profile/api-tokens) that may edit Zone, DNS and Cloudflare Pages, and Cloudflare's [access to your GitHub repository](https://developers.cloudflare.com/pages/configuration/git-integration/). Add this to your MCP client's configuration:

```json
{
  "mcpServers": {
    "spinup": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/lp-pyth/spinup-mcp", "spinup-mcp"],
      "env": {
        "PORKBUN_API_KEY": "...",
        "PORKBUN_SECRET_KEY": "...",
        "CLOUDFLARE_API_TOKEN": "...",
        "CLOUDFLARE_ACCOUNT_ID": "..."
      }
    }
  }
}
```

Keys are read from environment variables only. No tool accepts one, so they never pass through the conversation.

## Other decisions

- **Interrupted purchases:** a retry sends the same idempotency key, so Porkbun repeats its first answer and charges once. If the outcome stays unknown, Spinup says so.
- **Failures halfway:** results list every step. A bought domain is reported as bought even if DNS setup fails, and calling again continues from there.
- **Your existing setup:** Spinup doesn't overwrite DNS records or reuse another site's project. Before DNS moves or a zone is deleted, the page warns about websites and email that depend on it.
- **"No answer" is not "taken":** if a registry doesn't reply, the agent is told to try again.
- **Waiting:** many MCP clients give up on a call after about a minute. Spinup returns after 45 seconds and keeps the page open for 10 minutes.

## Limits

- The clients for Porkbun and Cloudflare are tested against scripted answers in the format of their API documentation. This version has not made a real purchase or deployment yet.
- An agent that can also run commands on your computer could look for the approval page there. Spinup protects against an agent's mistakes and injected instructions within MCP, and is no sandbox.
- One registrar, one host, GitHub only, and the approval page needs a browser on the same computer.

## Development

```sh
uv run pytest && uv run mypy && uv run ruff check .
```

| `src/spinup_mcp/` | |
|---|---|
| `server.py` | the MCP tools |
| `service.py` | the workflow and what needs approval |
| `approval.py` | the approval page |
| `providers.py` | what a registrar and a host must offer |
| `porkbun.py`, `cloudflare.py`, `demo.py` | the providers, real and imaginary |

[MIT](LICENSE)
