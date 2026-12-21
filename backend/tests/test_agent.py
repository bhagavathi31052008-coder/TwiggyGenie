import os
import pytest
import httpx
import httpx2

os.environ.setdefault("JWT_SECRET", "test-only-secret-key-longer-than-thirty-two-characters")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_auth.db")
os.environ.setdefault("SIMULATOR_KEY", "test-simulator-key")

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
            placed_call = next(call for call in ordered.json()["tool_calls"] if call["name"] == "place_order")
            order_id = placed_call["result"]["order_id"]
            with SessionLocal() as db:
                assert agent_routes._pending_confirmation(db, result["conversation_id"]) is None

            tracked = await client.post("/api/agent/chat", headers=headers,
                                        json={"message": f"Track my order {order_id}",
                                              "conversation_id": result["conversation_id"]})
            assert tracked.status_code == 200, tracked.text
            tracked_result = tracked.json()
            track_call = next(call for call in tracked_result["tool_calls"] if call["name"] == "track_order")
            assert track_call["arguments"] == {"order": {"order_id": order_id}}
            assert track_call["result"]["status"] == "PLACED"
            assert "PLACED" in tracked_result["reply"]
            assert str(track_call["result"]["eta_minutes"]) in tracked_result["reply"]
            assert "placed" not in tracked_result["reply"].casefold() or "is placed" in tracked_result["reply"].casefold()

            for _ in range(2):
                advanced = await client.post(f"/api/admin/orders/{order_id}/advance",
                                             headers={"X-Simulator-Key": "test-simulator-key"})
                assert advanced.status_code == 200, advanced.text
            located = await client.post("/api/agent/chat", headers=headers,
                                        json={"message": "Where is my order?",
                                              "conversation_id": result["conversation_id"]})
            assert located.status_code == 200, located.text
            located_result = located.json()
            located_call = next(call for call in located_result["tool_calls"] if call["name"] == "track_order")
            assert located_call["result"]["status"] == "PREPARING"
            assert str(located_call["result"]["eta_minutes"]) in located_result["reply"]

            cancel_attempt = await client.post("/api/agent/chat", headers=headers,
                                               json={"message": "Cancel my order",
                                                     "conversation_id": result["conversation_id"]})
            assert cancel_attempt.status_code == 200, cancel_attempt.text
            cancel_result = cancel_attempt.json()
            cancel_call = next(call for call in cancel_result["tool_calls"] if call["name"] == "cancel_order")
            assert cancel_call["arguments"] == {"order": {"order_id": order_id}}
            assert cancel_call["is_error"] is True  # PREPARING orders are correctly no longer cancellable.

            for _ in range(2):
                advanced = await client.post(f"/api/admin/orders/{order_id}/advance",
                                             headers={"X-Simulator-Key": "test-simulator-key"})
                assert advanced.status_code == 200, advanced.text
            delivered = await client.post("/api/agent/chat", headers=headers,
                                          json={"message": "Has my order been delivered?",
                                                "conversation_id": result["conversation_id"]})
            assert delivered.status_code == 200, delivered.text
            delivered_result = delivered.json()
            delivered_call = next(call for call in delivered_result["tool_calls"] if call["name"] == "track_order")
            assert delivered_call["arguments"] == {"order": {"order_id": order_id}}
            assert delivered_call["result"]["status"] == "DELIVERED"
            assert "DELIVERED" in delivered_result["reply"]
            assert "no remaining delivery eta" in delivered_result["reply"].casefold()
