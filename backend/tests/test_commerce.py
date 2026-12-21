import os
import asyncio
import httpx

os.environ.setdefault("JWT_SECRET", "test-only-secret-key-longer-than-thirty-two-characters")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_auth.db")

from app.db.models import Dish, Restaurant
from app.db.session import Base, SessionLocal, engine
from app.domain.dataset import load_and_validate
from app.main import app


def request(method, path, **kwargs):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, path, **kwargs)
    return asyncio.run(send())


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    restaurants, dishes, _ = load_and_validate(root / "data" / "twiggy_genie_v1")
    wanted_restaurants = {"R001", "R003", "R013"}
    with SessionLocal() as db:
        db.add_all([Restaurant(**r.model_dump()) for r in restaurants if r.id in wanted_restaurants])
        db.add_all([Dish(**d.model_dump()) for d in dishes if d.restaurant_id in wanted_restaurants])
        db.commit()


def token(allergens=None, budget=500, diet="veg", city="Bengaluru"):
    result = request("POST", "/api/eval/token", json={"diet": diet, "allergens": allergens or [],
                                                       "city": city, "budget": budget})
    return result.json()["token"]


def test_cart_guardrails_preview_confirmation_single_use_and_isolation():
    first = token()
    auth = {"Authorization": f"Bearer {first}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    preview = request("POST", "/api/cart/preview", headers=auth, json={})
    assert preview.status_code == 200
    confirmation_id = preview.json()["confirmation_id"]
    assert request("POST", "/api/orders", headers=auth, json={"confirmation_id": "bogus"}).status_code == 409
    order = request("POST", "/api/orders", headers=auth, json={"confirmation_id": confirmation_id})
    assert order.status_code == 200
    assert request("POST", "/api/orders", headers=auth, json={"confirmation_id": confirmation_id}).status_code == 409
    second = {"Authorization": f"Bearer {token()}"}
    assert request("GET", f"/api/orders/{order.json()['order_id']}", headers=second).status_code == 404


def test_allergen_closed_restaurant_and_budget_checks():
    auth = {"Authorization": f"Bearer {token(allergens=['tree_nut'])}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0003"}).status_code == 409
    closed_auth = {"Authorization": f"Bearer {token()}"}
    assert request("POST", "/api/cart/items", headers=closed_auth, json={"dish_id": "D0301"}).status_code == 409
    small_budget = {"Authorization": f"Bearer {token(budget=200)}"}
    assert request("POST", "/api/cart/items", headers=small_budget, json={"dish_id": "D0001"}).status_code == 409


def test_rest_catalogue_and_cart_apply_profile_aliases_and_do_not_relax_diet():
    milk_profile = {"Authorization": f"Bearer {token(allergens=['milk'], city='Delhi')}"}
    # The supplied dish is labelled dairy. The alias-aware guard must treat it as milk.
    menu = request("GET", "/api/restaurants/R003/menu", headers=milk_profile)
    assert menu.status_code == 200
    assert "D0053" not in {dish["id"] for dish in menu.json()}
    assert request("POST", "/api/cart/items", headers=milk_profile,
                   json={"dish_id": "D0053"}).status_code == 409

    veg_profile = {"Authorization": f"Bearer {token(diet='veg')}"}
    # An explicit query may narrow the profile but cannot expose non-vegetarian dishes.
    menu = request("GET", "/api/restaurants/R013/menu?diet=nonveg", headers=veg_profile)
    assert menu.status_code == 200
    assert all(dish["veg_type"] == "veg" for dish in menu.json())


def test_quantity_change_enforces_budget_and_address_ownership():
    auth = {"Authorization": f"Bearer {token(budget=500)}"}
    assert request("POST", "/api/cart/items", headers=auth,
                   json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    rejected = request("PATCH", "/api/cart/items/D0001", headers=auth, json={"quantity": 2})
    assert rejected.status_code == 409
    assert request("GET", "/api/cart", headers=auth).json()["items"][0]["quantity"] == 1

    other_auth = {"Authorization": f"Bearer {token()}"}
    foreign_address = request("POST", "/api/addresses", headers=other_auth,
                              json={"line": "123 Another Street", "city": "Bengaluru"})
    assert foreign_address.status_code == 201
    response = request("PUT", "/api/cart/address", headers=auth,
                       json={"address_id": foreign_address.json()["id"]})
    assert response.status_code == 404


def test_cart_mutation_invalidates_preview_and_high_value_requires_second_confirmation():
    auth = {"Authorization": f"Bearer {token(budget=5000)}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001"}).status_code == 200
    preview = request("POST", "/api/cart/preview", headers=auth, json={}).json()
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001"}).status_code == 200
    stale = request("POST", "/api/orders", headers=auth, json={"confirmation_id": preview["confirmation_id"]})
    assert stale.status_code == 409

    expensive_auth = {"Authorization": f"Bearer {token(budget=10000)}"}
    assert request("POST", "/api/cart/items", headers=expensive_auth,
                   json={"dish_id": "D0001", "quantity": 7}).status_code == 200
    expensive_preview = request("POST", "/api/cart/preview", headers=expensive_auth, json={}).json()
    assert expensive_preview["high_value_confirmation_required"] is True
    missing_second_confirm = request("POST", "/api/orders", headers=expensive_auth,
                                     json={"confirmation_id": expensive_preview["confirmation_id"]})
    assert missing_second_confirm.status_code == 409
    confirmed = request("POST", "/api/orders", headers=expensive_auth,
                        json={"confirmation_id": expensive_preview["confirmation_id"], "confirm_high_value": True})
    assert confirmed.status_code == 200
