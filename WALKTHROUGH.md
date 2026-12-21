# 20-minute Twiggy Genie walkthrough

This outline uses only verified local functionality. Do not present public deployment as complete until the public URLs and MCP client flow are tested.

## Minute-by-minute plan

| Time | Demonstration |
| --- | --- |
| 0–2 | State the problem and M1–M6 scope. Show the React app, FastAPI backend and `/mcp` endpoint. Note that the original JSON catalogue is the sole seed source. |
| 2–4 | Sign up or obtain an evaluation token. Explain PBKDF2 password hashes, signed expiring bearer tokens and user-scoped queries. |
| 4–7 | Ask for spicy vegetarian food under ₹300, within 30 minutes, avoiding peanuts. Show agent tool trace, MCP search/menu, profile-aware backend guardrails, cart and preview. |
| 7–9 | Change quantity and swap a dish. Explain that cart changes invalidate confirmations and budget/profile checks run again. |
| 9–11 | Confirm explicitly. Demonstrate `place_order` rejection without a valid preview id and high-value second confirmation. Track the placed order. |
| 11–14 | Use MCP Inspector against `/mcp`. Show the exact eight tools and the same bearer token. Run a safe search, cart view and preview. |
| 14–16 | Show the database tables and Alembic migration. Explain order snapshots and confirmation binding to user/cart/address. |
| 16–18 | Show the 40-intent evaluation report, metrics and failed cases. Be direct about catalogue gaps and the current deterministic planner’s limits. |
| 18–20 | Explain deployment topology, free tier limits, what still needs public URL verification, then take questions. |

## Code map and talking points

- `backend/app/auth/security.py`: PBKDF2-SHA256 password hashing and HS256 JWT creation. Password hashes include a per-user salt and iteration count.
- `backend/app/auth/routes.py`: signup/login, profile/address operations, and the required fresh-user `/api/eval/token` endpoint.
- `backend/app/commerce/service.py`: central diet/allergen validation, cart validation, Haversine ETA, digest generation, preview creation and atomic confirmation consumption.
- `backend/app/mcp_server/server.py`: official MCP SDK server, token verifier and exact typed tools. Each tool resolves the verified subject before touching commerce state.
- `backend/app/agent/routes.py`: persistent conversation, local constrained planner, optional OpenAI-compatible tool planner, MCP client, and SSE event trace. The default planner is deterministic and not an LLM.
- `backend/migrations/versions/4a949baa95e4_initial_schema.py`: versioned database schema. Dataset seeding remains separate and does not edit source JSON.
- `backend/evals/run_evaluation.py`: creates fresh evaluation tokens, runs every supplied intent, records traces and calculates success, violations, tool calls, latency and inference cost.
- `web/src/App.tsx`: signup/login, profile capture, chat, trace rendering, cart refresh and confirmation UX.

## Rehearse these security questions

**Can an agent prompt alone protect allergies?** No. The MCP and REST commerce services recheck profile and request allergens during additions and order preview/placement.

**Why does `place_order` need a confirmation id?** The id is random, expires after ten minutes, is bound to one user/cart/address digest, is invalidated after cart edits, and is consumed once with a conditional database update. Orders above ₹2,000 require a second confirmation flag.

**Why use MCP for the agent?** The local planner and optional model receive the same MCP tool contract as external clients. The agent does not directly write order records.

**What does ETA mean?** `prep_minutes + ceil(haversine_km / 20 km/h × 60)`. This is a transparent straight-line assumption, not a live traffic route. If there is no geocoded address, travel time is zero.

**What remains weak?** The default planner has limited natural-language coverage. App-level ownership checks are in place, but PostgreSQL RLS policies are not configured. The sample catalogue lacks some requested dishes, producing honest failed cases. Deployment and long-term availability must be demonstrated with real public URLs.
