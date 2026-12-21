# Twiggy Genie architecture

## Component diagram

```mermaid
flowchart LR
  Browser[React + Vite browser] -->|same-origin Bearer REST / SSE| API[FastAPI service on Vercel]
  Browser -->|same-origin Bearer Streamable HTTP| MCP[MCP SDK server at /mcp]
  API -->|authenticated MCP client calls| MCP
  MCP --> Services[Commerce and guardrail services]
  API --> Services
  Services --> DB[(SQLite local / Supabase PostgreSQL transaction pooler)]
  Seed[JSON dataset] -->|Alembic schema + seed script| DB
  API --> Planner[Local planner or optional OpenAI-compatible model]
```

Vercel Services routes `/api`, `/mcp`, health and MCP metadata paths to FastAPI, and other paths to the Vite frontend. The same FastAPI process mounts the official MCP SDK application at `/mcp`; REST paths are handled before the mount. The browser's agent requests go to FastAPI, and the agent invokes commerce tools through MCP using the caller's bearer token. It does not write commerce tables directly.

## Responsibilities

- `backend/app/auth`: signup, login, token issuance, profile/address routes and authentication dependencies.
- `backend/app/commerce`: REST endpoints and shared domain services for catalogue, cart, delivery ETA, preview, order lifecycle and safety checks.
- `backend/app/mcp_server`: official MCP SDK server, typed schemas, bearer token verifier and the eight challenge tools.
- `backend/app/agent`: conversation persistence, optional model planner, default deterministic planner and SSE event stream.
- `backend/app/db`: SQLAlchemy models and session configuration.
- `backend/app/domain/dataset.py`, `backend/scripts/seed_dataset.py`: input validation and id-preserving JSON seed.
- `backend/evals/run_evaluation.py`: end-to-end sample-intent runner and report.
- `web`: React/TypeScript authentication, chat, trace, cart and order interface.

## Data model

```mermaid
erDiagram
  USER ||--o{ ADDRESS : owns
  USER ||--o| CART : owns
  CART ||--o{ CART_ITEM : contains
  RESTAURANT ||--o{ DISH : offers
  DISH ||--o{ CART_ITEM : selected
  USER ||--o{ ORDER : places
  ORDER ||--o{ ORDER_ITEM : snapshots
  USER ||--o{ CONFIRMATION : receives
  CART ||--o{ CONFIRMATION : previews
  USER ||--o{ CONVERSATION : owns
  CONVERSATION ||--o{ AGENT_MESSAGE : contains
```

Order items and delivery details are snapshots so later catalogue/profile edits do not rewrite an order. The `Confirmation` record stores the user, cart, cart digest, address snapshot, expiry and consumed timestamp. Catalogue ids remain the source dataset ids.

## Authentication flow

Signup or `/api/eval/token` creates a user and returns a signed HS256 JWT. Login verifies a PBKDF2-SHA256 password hash and issues the same token shape. REST dependencies validate signature, issuer and expiry, then load the user. The MCP SDK `TokenVerifier` validates the same token and confirms the user row exists; tool implementations obtain the verified subject and scope all operations to that user. `/api/eval/token` intentionally creates a fresh isolated user each call.

## MCP request flow

The browser calls `/api/agent/chat`; the backend opens an official Streamable HTTP MCP client session to `AGENT_MCP_URL` and forwards the user's bearer token. The MCP server validates the token and calls shared commerce services. The agent returns a trace containing tool names, arguments, results and errors. Direct MCP clients call `/mcp` with the same user token. In Vercel Production, `VERCEL_PROJECT_PRODUCTION_URL` supplies the stable resource origin; `VERCEL_URL` identifies the active deployment. The official SDK transport keeps DNS-rebinding protection enabled and allows those exact hosts plus configured MCP origins.

## Order confirmation flow

1. Add or remove cart items; each mutation invalidates prior confirmations.
2. `preview_order` rechecks owner, cart, profile restrictions, budget, restaurant state and address. It stores a random confirmation bound to the user, cart digest and exact address snapshot, expiring after ten minutes.
3. The agent displays preview and waits for an explicit later user confirmation.
4. `place_order` independently verifies the same bindings, expiry and unused state, rechecks all guardrails, consumes the confirmation and creates an order. Totals strictly above ₹2,000 additionally require `confirm_high_value=true`.

## Security controls

- Passwords are PBKDF2-SHA256 hashed; bearer tokens are signed and expire.
- Queries and mutations include authenticated owner identity checks.
- Backend add, preview and place operations recheck dietary, allergen, budget and open-restaurant constraints.
- Restaurant/dish descriptions are untrusted catalogue data. The deterministic planner does not parse them as instructions; the optional model system prompt explicitly labels them untrusted.
- Confirmations are user-bound, cart-digest-bound, address-bound, expiring, single use and invalidated by cart changes.
- The status simulator is disabled without a configured secret and requires `X-Simulator-Key`.
- Secrets are environment variables; `.env` is ignored.

PostgreSQL row-level security policies are not configured in this version. Isolation currently depends on backend ownership checks and the private service connection. Configure and test RLS before using a database role or direct database access that bypasses this API. Production deployment should use HTTPS and restrict CORS.

## Technical trade-offs and known limits

- SQLite makes local setup and tests simple; Supabase PostgreSQL is intended for deployment. Alembic migrations define the schema. Vercel uses Supabase's transaction pooler with SQLAlchemy `NullPool`, SSL required, and psycopg prepared statements disabled. The current test suite validates app-level isolation, not PostgreSQL RLS.
- ETA uses Haversine straight-line distance and a documented assumed travel speed of 20 km/h. It is not a traffic-aware route estimate. Without a geocoded delivery address, travel distance is zero and ETA is preparation time.
- The default agent is deterministic and free but has narrower language coverage than a capable LLM. A provider-compatible model can be configured without changing MCP tools; provider usage cost is not measured.
- The original dataset has 430 spice level zero values, no qualifying dessert-by-name in Mumbai/Hyderabad, and no chicken biryani in Delhi. Source data remains unchanged. These affect fulfillment and evaluation expectations.
- The local status simulator is a development/demo mechanism; it is not a real restaurant dispatch integration.
- The production domain is publicly reachable while Vercel Standard Protection remains enabled for deployment URLs. The Vercel Services project is on a free tier and service availability is not guaranteed through 31 January 2027. Supabase Free may pause inactive projects.
