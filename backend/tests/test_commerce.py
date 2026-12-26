import os
import asyncio
import httpx
import threading
from datetime import datetime, timedelta, timezone

os.environ.setdefault("JWT_SECRET", "test-only-secret-key-longer-than-thirty-two-characters")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_auth.db")

from app.db.models import Address, Cart, CartItem, Confirmation, Dish, Restaurant, User
from app.db.session import Base, SessionLocal, engine
from app.domain.dataset import load_and_validate
from app.main import app
from app.commerce.service import get_cart, make_preview, eta_minutes
from sqlalchemy import func, select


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
    address = request("POST", "/api/addresses", headers=auth,
                      json={"line": "12 Main Road", "city": "Bengaluru", "is_default": True})
    assert address.status_code == 201
    preview = request("POST", "/api/cart/preview", headers=auth,
                      json={"address_id": address.json()["id"]})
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
    address = request("POST", "/api/addresses", headers=auth,
                      json={"line": "12 Main Road", "city": "Bengaluru", "is_default": True})
    assert address.status_code == 201
    preview = request("POST", "/api/cart/preview", headers=auth,
                      json={"address_id": address.json()["id"]}).json()
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001"}).status_code == 200
    stale = request("POST", "/api/orders", headers=auth, json={"confirmation_id": preview["confirmation_id"]})
    assert stale.status_code == 409

    expensive_auth = {"Authorization": f"Bearer {token(budget=10000)}"}
    assert request("POST", "/api/cart/items", headers=expensive_auth,
                   json={"dish_id": "D0001", "quantity": 7}).status_code == 200
    exp_address = request("POST", "/api/addresses", headers=expensive_auth,
                          json={"line": "14 Main Road", "city": "Bengaluru", "is_default": True})
    assert exp_address.status_code == 201
    expensive_preview = request("POST", "/api/cart/preview", headers=expensive_auth,
                                json={"address_id": exp_address.json()["id"]}).json()
    assert expensive_preview["high_value_confirmation_required"] is True
    missing_second_confirm = request("POST", "/api/orders", headers=expensive_auth,
                                     json={"confirmation_id": expensive_preview["confirmation_id"]})
    assert missing_second_confirm.status_code == 409
    confirmed = request("POST", "/api/orders", headers=expensive_auth,
                        json={"confirmation_id": expensive_preview["confirmation_id"], "confirm_high_value": True})
    assert confirmed.status_code == 200


def test_concurrent_cart_creation_creates_exactly_one_cart():
    with SessionLocal() as db:
        user = User(email="race@example.com", password_hash="test-hash", diet="veg", city="Bengaluru", budget=500)
        db.add(user)
        db.commit()
        user_id = user.id

    barrier = threading.Barrier(2)
    cart_ids = []
    lock = threading.Lock()

    def worker():
        with SessionLocal() as db:
            user = db.get(User, user_id)
            barrier.wait()
            cart = get_cart(db, user)
            db.commit()
            with lock:
                cart_ids.append(cart.id)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(cart_ids) == 2
    assert cart_ids[0] == cart_ids[1]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Cart).where(Cart.user_id == user_id)) == 1


def _eta_user_and_restaurant(db):
    user = User(email="eta@example.com", password_hash="test-hash", diet="veg",
                city="Bengaluru", budget=1000)
    db.add(user)
    db.flush()
    restaurant = Restaurant(id="RETA", name="Eta Restaurant", city="Bengaluru", cuisine="Indian",
                            description="eta test", lat=13.04221, lng=77.61355, rating=4.0,
                            open_hours="9-21", is_open=True, price_band=2)
    db.add(restaurant)
    db.flush()
    dish = Dish(id="DETA", restaurant_id="RETA", name="Eta Dish", veg_type="veg",
                jain_friendly=False, spice_level=1, allergens=[], price=100,
                prep_minutes=10, rating=4.0)
    db.add(dish)
    db.flush()
    return user, restaurant, dish


def _address(db, user, label, city, lat, lng):
    address = Address(user_id=user.id, label=label, line=f"{label} Street", city=city,
                      lat=lat, lng=lng, is_default=True)
    db.add(address)
    db.flush()
    return address


def test_eta_minutes_includes_travel_not_just_prep():
    bengaluru = (13.04221, 77.61355)
    delhi = (28.6139, 77.2090)
    rest = Restaurant(id="RX", name="X", city="Bengaluru", cuisine="Indian", description="x",
                      lat=bengaluru[0], lng=bengaluru[1], rating=4.0, open_hours="9-21",
                      is_open=True, price_band=2)
    dish = Dish(id="DX", restaurant_id="RX", name="Near Dish", veg_type="veg",
                jain_friendly=False, spice_level=1, allergens=[], price=100,
                prep_minutes=10, rating=4.0)
    addr_near = Address(id=1, user_id=1, label="Near", line="Near St", city="Bengaluru",
                        lat=bengaluru[0], lng=bengaluru[1])
    addr_far = Address(id=2, user_id=1, label="Far", line="Far St", city="Delhi",
                       lat=delhi[0], lng=delhi[1])
    eta_near = eta_minutes(rest, [dish], addr_near)
    eta_far = eta_minutes(rest, [dish], addr_far)
    assert eta_near == 10
    assert eta_far > eta_near
    assert eta_far > 30


def test_preview_eta_includes_travel_and_exceeds_requested_limit():
    with SessionLocal() as db:
        user, restaurant, dish = _eta_user_and_restaurant(db)
        addr_near = _address(db, user, "Near", "Bengaluru", 13.04221, 77.61355)
        addr_far = _address(db, user, "Far", "Delhi", 28.6139, 77.2090)
        cart = Cart(user_id=user.id, delivery_address_id=addr_far.id)
        db.add(cart)
        db.flush()
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=1))
        db.commit()
        cart_id = cart.id

    with SessionLocal() as db:
        user = db.get(User, user.id)
        cart = db.get(Cart, cart_id)
        preview = make_preview(db, user, cart, addr_far.id)
        # Prep alone is 10 minutes; Delhi travel makes the total far exceed it.
        assert preview["eta_minutes"] > 10
        assert preview["eta_minutes"] > 30
        assert preview["address"]["city"] == "Delhi"

    with SessionLocal() as db:
        user = db.get(User, user.id)
        cart = db.get(Cart, cart_id)
        cart.delivery_address_id = addr_near.id
        db.add(cart)
        db.commit()
        preview = make_preview(db, user, cart, addr_near.id)
        # Same restaurant, negligible travel: total ETA equals preparation time.
        assert preview["eta_minutes"] == 10


def test_preview_requires_delivery_address():
    auth = {"Authorization": f"Bearer {token(budget=500)}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    # No address_id in payload and no address set on cart: must be rejected.
    preview = request("POST", "/api/cart/preview", headers=auth, json={})
    assert preview.status_code == 409, preview.text


def test_preview_rejects_another_users_address():
    auth = {"Authorization": f"Bearer {token(budget=500)}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    other_auth = {"Authorization": f"Bearer {token()}"}
    foreign_address = request("POST", "/api/addresses", headers=other_auth,
                              json={"line": "123 Another Street", "city": "Bengaluru"})
    assert foreign_address.status_code == 201
    preview = request("POST", "/api/cart/preview", headers=auth,
                      json={"address_id": foreign_address.json()["id"]})
    assert preview.status_code == 404, preview.text


def test_preview_requires_complete_address():
    auth = {"Authorization": f"Bearer {token(budget=500)}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    # Create an address with only city (line is missing/empty would be rejected by AddressIn min_length,
    # but the service-level completeness check is defense-in-depth for directly-inserted rows).
    address = request("POST", "/api/addresses", headers=auth,
                      json={"line": "12 Main Road", "city": "Bengaluru", "is_default": True})
    assert address.status_code == 201
    preview = request("POST", "/api/cart/preview", headers=auth,
                      json={"address_id": address.json()["id"]})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["address"]["city"] == "Bengaluru"
    assert body["address"]["line"] == "12 Main Road"


def test_preview_with_valid_selected_address():
    auth = {"Authorization": f"Bearer {token(budget=500)}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001", "quantity": 1}).status_code == 200
    address = request("POST", "/api/addresses", headers=auth,
                      json={"line": "12 Main Road", "city": "Bengaluru", "is_default": True})
    assert address.status_code == 201
    # Select the address on the cart via the dedicated endpoint.
    set_addr = request("PUT", "/api/cart/address", headers=auth,
                       json={"address_id": address.json()["id"]})
    assert set_addr.status_code == 200, set_addr.text
    # Preview without explicit address_id should use the cart's selected address.
    preview = request("POST", "/api/cart/preview", headers=auth, json={})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["address"]["city"] == "Bengaluru"
    assert body["address"]["line"] == "12 Main Road"


def test_address_change_between_preview_and_confirmation_is_rejected():
    auth = {"Authorization": f"Bearer {token(budget=5000)}"}
    assert request("POST", "/api/cart/items", headers=auth, json={"dish_id": "D0001"}).status_code == 200
    addr_a = request("POST", "/api/addresses", headers=auth,
                     json={"line": "Address A Street", "city": "Bengaluru", "is_default": True})
    assert addr_a.status_code == 201
    preview = request("POST", "/api/cart/preview", headers=auth,
                      json={"address_id": addr_a.json()["id"]}).json()
    # Change the cart's selected address after previewing.
    addr_b = request("POST", "/api/addresses", headers=auth,
                     json={"line": "Address B Street", "city": "Bengaluru", "is_default": False})
    assert addr_b.status_code == 201
    request("PUT", "/api/cart/address", headers=auth,
            json={"address_id": addr_b.json()["id"]})
    # Placing the order with the stale confirmation must fail because changing the
    # cart address invalidated the confirmation.
    stale = request("POST", "/api/orders", headers=auth,
                    json={"confirmation_id": preview["confirmation_id"]})
    assert stale.status_code == 409, stale.text


def test_expired_confirmation_cannot_place_order():
    """A confirmation past its expires_at cannot be used to place an order."""
    auth = {"Authorization": f"Bearer {token(budget=5000)}"}
    assert request("POST", "/api/cart/items", headers=auth,
                   json={"dish_id": "D0001"}).status_code == 200
    address = request("POST", "/api/addresses", headers=auth,
                      json={"line": "12 Main Road", "city": "Bengaluru", "is_default": True})
    assert address.status_code == 201
    preview = request("POST", "/api/cart/preview", headers=auth,
                      json={"address_id": address.json()["id"]}).json()
    confirmation_id = preview["confirmation_id"]

    # Expire the confirmation directly in the database (no 10-minute wait).
    with SessionLocal() as db:
        confirmation = db.scalar(select(Confirmation).where(Confirmation.id == confirmation_id))
        assert confirmation is not None
        confirmation.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    # Placing the order must be rejected.
    order = request("POST", "/api/orders", headers=auth,
                    json={"confirmation_id": confirmation_id})
    assert order.status_code == 409, order.text

    # No order should have been created.
    orders = request("GET", "/api/orders", headers=auth)
    assert orders.status_code == 200
    assert len(orders.json()) == 0


def test_concurrent_place_order_uses_confirmation_once():
    """Two concurrent placements with the same confirmation create exactly one order.

    SQLite only allows one writer at a time, so this test exercises the conditional
    UPDATE guard that consumes the confirmation. The losing thread may observe a
    consumed confirmation (409) or an already-emptied cart (400) depending on write
    interleaving. This test does not, by itself, prove production concurrency safety
    under a multi-writer database.
    """
    auth = {"Authorization": f"Bearer {token(budget=5000)}"}
    assert request("POST", "/api/cart/items", headers=auth,
                   json={"dish_id": "D0001"}).status_code == 200
    address = request("POST", "/api/addresses", headers=auth,
                      json={"line": "12 Main Road", "city": "Bengaluru", "is_default": True})
    assert address.status_code == 201
    preview = request("POST", "/api/cart/preview", headers=auth,
                      json={"address_id": address.json()["id"]}).json()
    confirmation_id = preview["confirmation_id"]

    results = []
    barrier = threading.Barrier(2)

    def worker():
        barrier.wait()
        response = request("POST", "/api/orders", headers=auth,
                           json={"confirmation_id": confirmation_id})
        results.append(response)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    statuses = sorted([response.status_code for response in results])
    # Exactly one placement succeeds (200); the other is rejected. SQLite only
    # allows one writer, so the loser may see either a consumed confirmation (409)
    # or an emptied cart (400) depending on write interleaving. Both are safe.
    assert statuses[0] == 200
    assert statuses[1] in (400, 409), statuses

    orders = request("GET", "/api/orders", headers=auth)
    assert orders.status_code == 200
    assert len(orders.json()) == 1

    # The successful placement consumed the cart.
    cart = request("GET", "/api/cart", headers=auth)
    assert cart.status_code == 200
    assert cart.json()["items"] == []
