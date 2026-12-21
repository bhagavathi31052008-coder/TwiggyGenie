from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.auth.routes import router as auth_router
from app.agent.routes import router as agent_router
from app.commerce.routes import router as commerce_router
from app.core.config import get_settings
from app.mcp_server.server import mcp, mcp_app

settings = get_settings()


@asynccontextmanager
async def lifespan(application):
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(auth_router)
app.include_router(commerce_router)
app.include_router(agent_router)


@app.get("/health")
def health():
    from app.db.session import engine
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}


# Mounted after API routes: this keeps /mcp served by the official MCP SDK's
# Streamable HTTP transport while preserving the REST API on the same host.
app.mount("/", mcp_app)
