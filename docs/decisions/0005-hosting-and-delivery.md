# ADR-0005: Hosting — Vercel (web), container host (API), Supabase (data), GitHub Actions (CI)

- **Status:** accepted (2026-12-14, M5 kickoff; API host chosen: Render free web service)
- **Date:** 2026-10-27
- **Requirements:** NFR-Portability, NFR-Availability, FR-13

## Proposal

| Piece           | Host                               | Why                                                             |
| --------------- | ---------------------------------- | --------------------------------------------------------------- |
| `apps/web`      | Vercel Hobby                       | First-class Next.js, preview deploy per PR, official MCP server |
| `services/api`  | Render / Railway / Fly.io (Docker) | Same Dockerfile everywhere; pick on free-tier terms at M5       |
| DB/Auth/Storage | Supabase                           | ADR-0003                                                        |
| Errors          | Sentry (free)                      | Frontend + API, has an MCP server for Claude Code triage        |
| LLM traces      | Langfuse cloud (free)              | Latency/cost/eval traces (FR-13)                                |
| CI              | GitHub Actions                     | `.github/workflows/ci.yml`                                      |

## Consequences

Free API hosts sleep when idle → first request is slow; acceptable for a portfolio demo, documented in the runbook. Re-evaluate before any pilot.

## Decision (2026-12-14)

The API host is **Render, free web service, Docker** (`render.yaml` Blueprint at the repo root). Checked on 2026-12-14 against the hosts' own pages:

| Host    | Free terms for a new account                                                  | Verdict                                        |
| ------- | ----------------------------------------------------------------------------- | ---------------------------------------------- |
| Render  | 750 instance hours a month, no card, sleeps after 15 min idle, ~1 min wake-up | **chosen**: runs our Dockerfile as is, no card |
| Railway | 30-day trial, then a small monthly credit, sleeps after 5–10 min              | credit-based; the trial ends                   |
| Fly.io  | trial of 2 machine hours or 7 days, then pay as you go with a card            | not free                                       |

The web app stays on **Vercel Hobby** (project root `apps/web`). Sentry and Langfuse stay optional: the API logs JSON to stdout (Render keeps it) and reports health and aggregate operational numbers itself (M5 S6), so nothing needs a third account to be observable.

Deploys run from `.github/workflows/deploy.yml` after CI passes on `main`: apply migrations to the hosted database, trigger the Render deploy hook, then smoke-test `/health/ready`. The workflow skips (and says so) while its secrets are missing, so CI stays green before the owner creates the accounts.

Cold starts of about a minute are accepted for a portfolio demo and stated on the site; a scheduled smoke check (`ops-smoke.yml`) fails loudly if the deployed API is down.

### Implementation notes (M5 S8, 2026-12-14)

- The deploy hook is called with `ref=<sha>` so Render builds the commit CI tested, not whatever `main` is by then; `/health` reports Render's `RENDER_GIT_COMMIT` as `release` so the workflow waits for that build, not the old one.
- Render's `preDeployCommand` is for paid services only, so migrations run from the workflow (session pooler, IPv4), before the hook.
- The API connects through Supabase's session pooler (port 5432): Render has no outbound IPv6 and the transaction pooler doesn't support prepared statements.
- Roles on the hosted database change through the audited `grant_platform_admin` and demo-seed scripts, run from the `Hosted admin` workflow; the demo gym's join code stays out of the public Actions logs.
