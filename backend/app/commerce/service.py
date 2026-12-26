import hashlib
import json
import math
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Address, Cart, CartItem, Confirmation, Dish, Order, Restaurant, User


def diet_allows(diet: str, dish: Dish) -> bool:
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "eggetarian":
        return dish.veg_type != "nonveg"
    return diet == "nonveg"


def allergen_matches(declared: str, contained: str) -> bool:
    aliases = {"dairy": {"dairy", "milk"}, "milk": {"dairy", "milk"},
               "gluten": {"gluten", "wheat"}, "wheat": {"gluten", "wheat"},
               "peanut": {"peanut", "peanuts"}, "peanuts": {"peanut", "peanuts"}}
    left, right = declared.strip().casefold(), contained.strip().casefold()
    if aliases.get(left, {left}) & aliases.get(right, {right}):
        return True
    left_norm, right_norm = left.replace("_", " "), right.replace("_", " ")
    return bool(left_norm and (left_norm in right_norm or right_norm in left_norm))


def dish_violations(user: User, dish: Dish, additional_allergens: list[str] | None = None) -> list[str]:
    violations = []
    if not diet_allows(user.diet, dish):
        violations.append(f"dish does not meet {user.diet} diet")
    declared = [str(a).strip().casefold() for a in [*user.allergens, *(additional_allergens or [])]]
    contained = [str(a).strip().casefold() for a in dish.allergens]
    if any(a and any(allergen_matches(a, c) for c in contained) for a in declared):
        violations.append("dish contains a declared allergen")
    return violations


def get_cart(db: Session, user: User) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is not None:
        return cart
    cart = Cart(user_id=user.id)
    db.add(cart)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
        if cart is None:
            raise
    return cart


def cart_rows(db: Session, cart: Cart):
    rows = db.execute(select(CartItem, Dish, Restaurant).join(Dish, CartItem.dish_id == Dish.id)
                      .join(Restaurant, Dish.restaurant_id == Restaurant.id).where(CartItem.cart_id == cart.id)).all()
    return rows


def checked_cart(db: Session, user: User, cart: Cart):
    rows = cart_rows(db, cart)
    if not rows:
        raise HTTPException(400, "Cart is empty")
    restaurants = {restaurant.id for _, _, restaurant in rows}
    if len(restaurants) != 1:
        raise HTTPException(409, "A cart can contain dishes from only one restaurant")
    restaurant = rows[0][2]
    if not restaurant.is_open:
        raise HTTPException(409, "This restaurant is closed and cannot accept orders")
    violations = [(dish.id, why) for _, dish, _ in rows for why in dish_violations(user, dish)]
    if violations:
        raise HTTPException(409, {"message": "Cart violates your dietary or allergen profile", "violations": violations})
    total = sum(dish.price * item.quantity for item, dish, _ in rows)
    if total > user.budget:
        raise HTTPException(409, {"message": "Cart exceeds your profile budget", "total": total, "budget": user.budget})
    return rows, restaurant, total


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def eta_minutes(restaurant: Restaurant, dishes: list[Dish], address: Address | None) -> int:
    distance = haversine_km(restaurant.lat, restaurant.lng, address.lat, address.lng) if address and address.lat is not None and address.lng is not None else 0
    travel = distance / get_settings().delivery_speed_kmh * 60
    return math.ceil(max(d.prep_minutes for d in dishes) + travel)


def cart_digest(rows, address_id: int | None, delivery_snapshot: dict) -> str:
    items = sorted((dish.id, item.quantity, dish.price) for item, dish, _ in rows)
    return hashlib.sha256(json.dumps({"items": items, "address_id": address_id,
                                      "delivery": delivery_snapshot}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def invalidate_confirmation(db: Session, cart_id: int):
    db.execute(Confirmation.__table__.delete().where(Confirmation.cart_id == cart_id))


def cart_view(db: Session, user: User, cart: Cart) -> dict:
    rows = cart_rows(db, cart)
    total = sum(d.price * item.quantity for item, d, _ in rows)
    return {"items": [{"dish_id": d.id, "name": d.name, "restaurant_id": r.id, "restaurant": r.name,
                       "quantity": item.quantity, "unit_price": d.price, "line_total": d.price * item.quantity}
                      for item, d, r in rows], "total": total, "budget": user.budget,
            "within_budget": total <= user.budget, "delivery_city": user.city,
            "delivery_address_id": cart.delivery_address_id}


def make_preview(db: Session, user: User, cart: Cart, address_id: int | None):
    # Resolve the delivery address: explicit payload first, then the cart's saved address.
    if address_id is None:
        address_id = cart.delivery_address_id
    if address_id is None:
        raise HTTPException(409, "A delivery address is required before previewing an order")
    address = db.scalar(select(Address).where(Address.id == address_id, Address.user_id == user.id))
    if address is None:
        raise HTTPException(404, "Delivery address not found")
    if not address.line or not address.line.strip() or not address.city or not address.city.strip():
        raise HTTPException(409, "Delivery address is incomplete; provide street and city")
    rows, restaurant, total = checked_cart(db, user, cart)
    dishes = [dish for _, dish, _ in rows]
    delivery_snapshot = {"id": address.id, "label": address.label, "line": address.line,
                         "city": address.city, "lat": address.lat, "lng": address.lng}
    digest = cart_digest(rows, address_id, delivery_snapshot)
    invalidate_confirmation(db, cart.id)
    confirmation_id = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(minutes=10)
    db.add(Confirmation(id=confirmation_id, user_id=user.id, cart_id=cart.id, address_id=address_id,
                        delivery_snapshot=delivery_snapshot,
                        cart_digest=digest, total=total, expires_at=expires))
    db.commit()
    return {"confirmation_id": confirmation_id, "expires_at": expires.isoformat(), "total": total,
            "budget": user.budget, "high_value_confirmation_required": total > get_settings().high_value_reconfirm_inr,
            "restaurant": {"id": restaurant.id, "name": restaurant.name},
            "items": [{"dish_id": d.id, "name": d.name, "quantity": it.quantity, "unit_price": d.price,
                       "line_total": it.quantity * d.price} for it, d, _ in rows],
            "address": delivery_snapshot,
            "eta_minutes": eta_minutes(restaurant, dishes, address)}


def create_order(db: Session, user: User, cart: Cart, confirmation_id: str, confirm_high_value: bool):
    confirmation = db.scalar(select(Confirmation).where(Confirmation.id == confirmation_id,
                                                       Confirmation.user_id == user.id,
                                                       Confirmation.cart_id == cart.id).with_for_update())
    now = datetime.now(timezone.utc)
    expires_at = confirmation.expires_at if confirmation is not None else None
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if confirmation is None or confirmation.used_at is not None or expires_at <= now:
        raise HTTPException(409, "Confirmation is missing, expired, already used or belongs to another cart")
    rows, restaurant, total = checked_cart(db, user, cart)
    if cart_digest(rows, confirmation.address_id, confirmation.delivery_snapshot) != confirmation.cart_digest:
        raise HTTPException(409, "Cart or delivery address changed; preview the order again")
    if total != confirmation.total:
        raise HTTPException(409, "Order total changed; preview the order again")
    if total > get_settings().high_value_reconfirm_inr and not confirm_high_value:
        raise HTTPException(409, "Order exceeds ₹2,000 and requires explicit high-value confirmation")
    address_id = confirmation.address_id
    address = db.scalar(select(Address).where(Address.id == address_id, Address.user_id == user.id)) if address_id else None
    dishes = [dish for _, dish, _ in rows]
    order_id = secrets.token_urlsafe(18)
    order = Order(id=order_id, user_id=user.id, status="PLACED", total=total,
                  delivery_address_id=address_id,
                  address_snapshot=confirmation.delivery_snapshot,
                  items_snapshot=[{"dish_id": d.id, "name": d.name, "quantity": it.quantity, "unit_price": d.price}
                                  for it, d, _ in rows], eta_minutes=eta_minutes(restaurant, dishes, address))
    # The conditional write makes consumption single-use even on databases where
    # SELECT FOR UPDATE is ignored (notably SQLite used by local development).
    consumed = db.execute(update(Confirmation).where(
        Confirmation.id == confirmation.id,
        Confirmation.user_id == user.id,
        Confirmation.cart_id == cart.id,
        Confirmation.used_at.is_(None),
        Confirmation.expires_at > now,
    ).values(used_at=now).execution_options(synchronize_session=False))
    if consumed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Confirmation was already used or expired; preview the order again")
    db.add(order)
    for item, _, _ in rows:
        db.delete(item)
    db.commit()
    return order
