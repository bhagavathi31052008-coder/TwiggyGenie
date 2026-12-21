# Deployment preparation

`render.yaml` describes a free Render API + static UI deployment. Set `DATABASE_URL` to a Neon free PostgreSQL connection string in Render and set `CORS_ORIGINS` to the deployed static-site origin. Neon is used because Render's free PostgreSQL databases expire after 30 days; Neon Free has scale-to-zero and usage caps. Render's free web service sleeps after inactivity, so the first request can be cold and availability is subject to free-tier limits. Do not claim the service will remain continuously available through 31 January 2027.

1. Create a Neon free PostgreSQL project and keep its connection string private. Its free usage limits and scale-to-zero behavior apply.
2. Configure `JWT_SECRET` with a cryptographically random value, `JWT_ISSUER`, `CORS_ORIGINS`, `MCP_RESOURCE_URL`, `MCP_ISSUER_URL`, and `AGENT_MCP_URL` for the final HTTPS backend URL.
3. Connect the GitHub repository to Render and apply `render.yaml`. Enter the Neon connection string and the static-site origin when prompted for `sync: false` variables.
4. Run `python -m alembic upgrade head` and `python scripts/seed_dataset.py` once against the production database.
5. Verify `/health`, sign-up/login, `/api/eval/token`, MCP Inspector with bearer auth, a preview/place flow, tracking and cancellation.
6. Use HTTPS, restrict CORS, keep secrets out of source and logs, back up PostgreSQL, and monitor availability through 31 January 2027.
7. Do not enable a paid tier or purchase a domain/service without explicit owner approval.

The evaluation endpoint creates persistent users. Use a dedicated evaluation database or periodically remove evaluation accounts and their related records under a documented retention policy.

Free-tier facts checked 21 December 2026: [Render Free](https://render.com/docs/free) includes static sites and web services, but free web instances spin down after 15 minutes of inactivity and Render Free Postgres expires after 30 days. [Neon Free](https://neon.com/docs/introduction/plans) provides 100 CU-hours/month, 1 GB storage and 5 GB public transfer per project; compute scales to zero after five minutes. Those terms can change and do not provide a 2027 uptime guarantee.
