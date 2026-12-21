# Vercel + Supabase deployment

The repository uses one Vercel Services project. `vercel.json` routes the Vite frontend and FastAPI/MCP backend on one origin. Supabase PostgreSQL is accessed only by the backend through its shared transaction pooler. No Supabase key is exposed to the browser.

## Current rollout status (21 December 2026)

The Vercel Services production build completed successfully. A sanitized diagnostic on the latest deployment confirmed that the function reads Production `DATABASE_URL`, parses the shared pooler username `postgres.<project-ref>` on port 6543, and receives `authentication_failed` from a read-only `SELECT 1`. This rules out a stale deployment value and the earlier username-format issue. No production migration or catalogue seed has completed; the stored database password is wrong, outdated, or not URL-encoded correctly. Vercel Authentication still protects deployment URLs, so the current Vercel URL is not public. Do not report production deployment complete until the database connection and public verification checklist below pass.

## Free-tier limits

- Vercel Services are currently in beta on all plans. Vercel Hobby is free; Python Functions have a 300 second maximum duration. Keep usage within Hobby quotas.
- Supabase Free provides PostgreSQL, but pauses projects after a week of low activity. Database size, egress, compute and uptime are limited; this is not a continuous-availability guarantee through 31 January 2027.
- Do not enable a paid plan or add paid services.

## Project settings

Import `bhagavathi31052008-coder/TwiggyGenie` in Vercel and use the repository root. Vercel reads the root `vercel.json` Services config. Enable Vercel system environment variables so the backend receives `VERCEL_URL`; the app uses it to set MCP issuer/resource URLs and its internal MCP client URL.

Create a Supabase Free project. In the Supabase **Connect** dialog, copy the **Transaction pooler** URI (port 6543). Configure these variables in the Vercel project for Production:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | Supabase transaction pooler URI, with the database password URL-encoded and `sslmode=require` |
| `JWT_SECRET` | Random secret at least 32 characters; generate/store it in Vercel |
| `JWT_ISSUER` | `twiggy-genie` |
| `CORS_ORIGINS` | `https://inspector.modelcontextprotocol.io,http://localhost:6274` for MCP Inspector; the frontend itself is same-origin |
| `DELIVERY_SPEED_KMH` | `20` |
| `HIGH_VALUE_RECONFIRM_INR` | `2000` |
| `TOKEN_TTL_SECONDS` | `3600` |

Leave `SIMULATOR_KEY` unset unless the status simulator is intentionally needed. `MCP_RESOURCE_URL`, `MCP_ISSUER_URL`, `AGENT_MCP_URL` and `PUBLIC_BASE_URL` are derived from `VERCEL_URL`; no Vercel deployment URL is hard-coded into the repository. Set any overrides only in Vercel environment settings.

Supabase recommends its shared transaction pooler for serverless connections. The backend detects port 6543, uses SQLAlchemy `NullPool`, requests SSL, and sets psycopg `prepare_threshold=None` because Supavisor transaction mode does not support prepared statements. Use the URI copied from Supabase rather than composing the pooler host or username yourself.

For the shared transaction pooler, Supabase expects a username of `postgres.<project-ref>`. Copy the complete URI from **Connect → Transaction pooler**, replace only the password placeholder, URL-encode reserved password characters, and keep `sslmode=require`. See [Supabase's password authentication troubleshooting](https://supabase.com/kb/troubleshooting/fatal-password-authentication-failed) for the username and encoding rules.

## Schema and catalogue seed

The Vercel function does not mutate the database during build or cold start. After Production variables are configured and the Vercel project is linked locally, run migrations and seed from the repository root using Vercel's production environment injection:

```powershell
$env:PYTHONPATH = 'backend'
npx vercel env run --environment production -- python -m alembic -c backend/alembic.ini upgrade head
npx vercel env run --environment production -- python -m scripts.seed_dataset
Remove-Item Env:PYTHONPATH
```

The seed command reads the checked-in original JSON under `data/twiggy_genie_v1`; it preserves source IDs and leaves existing source IDs unchanged. The commands read secrets from Vercel and do not print the connection string. Do not copy production variables to tracked files.

Deploy the `main` branch from the Vercel dashboard or run `npx vercel --prod` after linking the project. Every Vercel preview shares the project variables unless separate environment values are configured; use a separate Supabase project for preview data if preview deployments will write data.

## Public verification checklist

1. `GET /health` returns `{"status":"ok"}` and exercises the Supabase connection.
2. Signup/login and `POST /api/eval/token` return usable bearer tokens.
3. An MCP client/Inspector connects to `/mcp` and lists the exact eight tools.
4. Search, menu, add, cart view, preview, explicit confirmation/place, track and cancellation work with authenticated ownership.
5. Verify allergen/diet/budget rejections, closed restaurant rejection and high-value reconfirmation.
6. Verify the frontend chat, tool traces, cart and order preview on the production origin.
7. Review Vercel Function logs and Supabase usage, and confirm no environment secrets are in GitHub.

Do not claim deployment is complete until these checks pass against the public production URL. Supabase Free may pause after low activity, and Vercel/Supabase free tiers have limits; monitor the app if availability through 31 January 2027 is required.
