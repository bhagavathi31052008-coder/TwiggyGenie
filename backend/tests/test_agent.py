import os
import pytest
import httpx
import httpx2

os.environ.setdefault("JWT_SECRET", "test-only-secret-key-longer-than-thirty-two-characters")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_auth.db")

from app.db.models import Dish, Restaurant
from app.db.session import Base, SessionLocal, engine
from app.domain.dataset import load_and_validate
from app.main import app
from app.mcp_server.server import mcp
from app.agent import routes as agent_routes


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    restaurants, dishes, _ = load_and_validate(root / "data" / "twiggy_genie_v1")
    with SessionLocal() as db:
        db.add(next(Restaurant(**r.model_dump()) for r in restaurants if r.id == "R001"))
        db.add_all([Dish(**d.model_dump()) for d in dishes if d.restaurant_id == "R001"])
        db.commit()


@pytest.mark.anyio
async def test_local_agent_uses_remote_mcp_and_waits_for_confirmation(monkeypatch):
    real_client = httpx2.AsyncClient

    def in_process_http_client(**kwargs):
        return real_client(transport=httpx2.ASGITransport(app=app, client=("127.0.0.1", 8000)), **kwargs)

    monkeypatch.setattr(agent_routes.httpx2, "AsyncClient", in_process_http_client)
    async with mcp.session_manager.run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://localhost:8000") as client:
            auth_response = await client.post("/api/eval/token", json={"diet": "veg", "allergens": [],
                                                                       "city": "Bengaluru", "budget": 1000})
            headers = {"Authorization": f"Bearer {auth_response.json()['token']}"}
            contract = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                                         headers={**headers, "Accept": "application/json, text/event-stream"})
            assert contract.status_code == 200, contract.text
            tool_names = {tool["name"] for tool in contract.json()["result"]["tools"]}
            assert tool_names == {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
                                  "preview_order", "place_order", "track_order", "cancel_order"}
            added = await client.post("/api/agent/chat", headers=headers, json={"message": "Order idli under 400"})
            assert added.status_code == 200, added.text
            result = added.json()
            assert any(call["name"] == "add_to_cart" for call in result["tool_calls"])
            adjusted = await client.post("/api/agent/chat", headers=headers,
                                         json={"message": "make it two", "conversation_id": result["conversation_id"]})
            assert adjusted.status_code == 200, adjusted.text
            swapped = await client.post("/api/agent/chat", headers=headers,
                                        json={"message": "swap the idli for something less spicy",
                                              "conversation_id": result["conversation_id"]})
            assert swapped.status_code == 200, swapped.text
            assert "swapped" in swapped.json()["reply"].casefold()
            preview = await client.post("/api/agent/chat", headers=headers,
                                        json={"message": "preview my cart", "conversation_id": result["conversation_id"]})
            assert preview.status_code == 200, preview.text
            assert preview.json()["awaiting_confirmation"] is True
            ordered = await client.post("/api/agent/chat", headers=headers,
                                        json={"message": "confirm", "conversation_id": result["conversation_id"]})
            assert ordered.status_code == 200, ordered.text
            assert any(call["name"] == "place_order" for call in ordered.json()["tool_calls"])
            assert "placed" in ordered.json()["reply"].casefold()
