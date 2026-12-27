# Twiggy Genie

Twiggy Genie is a food ordering application for the AI Engineer Round 2 challenge. The repository contains a FastAPI commerce API, an authenticated MCP Streamable HTTP server, a React/Vite client, a local deterministic conversational planner, and an evaluation runner.

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for the component diagram, database model, authentication and confirmation flows, and security controls.

## Current implementation status

| Requirement | Status |
| --- | --- |
| M1 Auth and profiles | Signup/login, signed bearer tokens, evaluation token, profile and delivery addresses implemented. App-level owner checks isolate records. |
| M2 Commerce | Dataset-backed restaurant/menu search, carts, order tracking/cancellation and keyed status simulator implemented. ETA uses preparation time plus haversine travel distance at 20 km/h. |
| M3 MCP | Official Python MCP SDK Streamable HTTP at `/mcp`, bearer token verification and all eight required typed tools implemented. |
| M4 Genie | Persistent conversations, SSE response/tool trace, MCP-driven local planner, optional OpenAI-compatible model endpoint, preview and explicit confirmation implemented. The default local planner is rule-based and has limited language coverage. |
| M5 Guardrails | Backend diet/allergen/budget/closed restaurant checks and bound, expiring, single-use cart confirmations implemented. High value orders need an additional flag. |
| M6 Evals | Runner exercises the supplied intents and writes per-intent traces, metrics and failures. Latest 40-intent run: 87.5% task success, 0 recorded constraint violations, 6.05 mean tool calls, 1.213 s mean request latency, and $0 local inference cost. |

The latest evaluation report is `backend/eval_40_report.json`; it includes each intent, tool trace, failures and aggregate metrics. Five cases remain failed: the ten-item Pune paneer biryani request did not receive the expected high-value prompt, two chicken biryani requests did not receive a preview, and two dessert requests did not receive a matching preview. The Pune profile budget is ₹400, so budget enforcement must take priority over a high-value order prompt. These cases remain visible in the report and were not reclassified as successes.

The dataset is unchanged at `data/twiggy_genie_v1`. Its README identifies 120 restaurants, 3,000 dishes and 40 intents. Validation found no missing restaurant references and nine closed restaurants. There are 430 dishes with `spice_level=0`, despite the README saying 1–5; source values are retained and documented by the validator rather than altered.

## Requirements

- Python 3.11 for local development. Vercel's current Python runtime requires Python 3.12 or newer, so production uses Python 3.12.
- Node.js/npm
- PostgreSQL for production; SQLite is supported for local development and tests
- No paid service is required for local operation

## Setup (Windows PowerShell)

From the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set a random `JWT_SECRET` of at least 32 characters. Keep `.env` private. For PostgreSQL, set `DATABASE_URL` to the SQLAlchemy PostgreSQL URL and ensure the database exists. For local SQLite, use the checked-in example value.

Apply the schema and seed the exact supplied JSON dataset:

```powershell
Set-Location backend
python -m alembic upgrade head
python -m scripts.seed_dataset
python -m scripts.seed_dataset --check
```

Start the backend and MCP endpoint:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Start the frontend in a second terminal:

```powershell
Set-Location web
npm.cmd install
npm.cmd run dev
```

Open the Vite URL printed by npm (normally `http://localhost:5173`). Configure `AGENT_MCP_URL` to the reachable backend `/mcp` URL when the service does not use the default local address. The optional model endpoint can be an OpenAI-compatible local endpoint; leave `AGENT_MODEL` empty to use the built-in local planner.

## Evaluation token

With the API running and database migrated, create a fresh isolated evaluation account:

```powershell
$body = @{ diet = 'veg'; allergens = @('peanut'); city = 'Bengaluru'; budget = 500 } | ConvertTo-Json
$result = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType 'application/json' -Body $body
$result.token
```

Use it as `Authorization: Bearer <token>` for the REST API and MCP endpoint.

## MCP client

Connect a Streamable HTTP MCP client or MCP Inspector to `http://127.0.0.1:8000/mcp`, with the evaluation/user bearer token configured as its Authorization header. The server exposes `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. `place_order` requires the unexpired confirmation ID from `preview_order`.

## Tests and evaluation

Run backend tests from `backend`:

```powershell
$env:JWT_SECRET = 'local-test-secret-at-least-32-characters-long'
$env:DATABASE_URL = 'sqlite:///./test_auth.db'
python -m pytest -q
```

Latest verified result: **108 passed** across two consecutive full-suite runs (`pytest evals tests`), 0 failed, 0 errors, 0 skipped. Latest verification command `pytest evals tests` completed in 31.30 seconds. Frontend production build: `npm.cmd run build` succeeded. Migration to a fresh SQLite database was also verified.

With the API running, run all supplied intents:

```powershell
python -m evals.run_evaluation --api http://127.0.0.1:8000 --limit 40 --output eval_40_report.json
```

The evaluation report is written in the backend directory. It contains individual outcomes, tool traces, failure reasons, task success rate, constraint violations, mean tool calls, mean latency and inference cost note. The cost is $0 for the local planner. If using an external model endpoint, actual provider cost is not metered by this runner.

## Deployment

Production is deployed at [twiggy-genie-psi.vercel.app](https://twiggy-genie-psi.vercel.app) using Vercel Services and Supabase PostgreSQL. The production website and `/health` are publicly reachable; private REST and MCP endpoints reject unauthenticated requests. Vercel Standard Protection remains enabled for deployment URLs. See [DEPLOYMENT.md](DEPLOYMENT.md) for verified results.

Only Vercel Hobby and Supabase Free are intended. Supabase Free can pause an inactive database after a week; free-tier limits do not guarantee uninterrupted availability through 31 January 2027. Do not enable paid plans.

## AI usage log

AI assistance was used to inspect architecture, draft and refine application code, tests, evaluation logic and documentation. The developer should review and understand each change. AI-generated claims were checked against local test output and the supplied dataset; no evaluation results were invented. No external paid inference was used in the recorded evaluation.
