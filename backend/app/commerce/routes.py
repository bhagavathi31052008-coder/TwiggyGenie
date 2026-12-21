from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import current_user
from app.commerce.schemas import CartAddIn, CartAddressIn, CartOut, CartQuantityIn, PlaceOrderIn, PreviewIn
from app.commerce.service import (cart_rows, cart_view, create_order, diet_allows, dish_violations, get_cart,
                                  invalidate_confirmation, make_preview)
from app.core.config import get_settings
from app.db.models import Address, CartItem, Dish, Order, Restaurant, User
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["commerce"])


@router.get("/restaurants")
def search_restaurants(q: str | None = None, city: str | None = None, cuisine: str | None = None,
                       diet: str | None = None, max_price: int | None = Query(default=None, ge=1),
                       min_rating: float | None = Query(default=None, ge=0, le=5),
                       lat: float | None = Query(default=None, ge=-90, le=90),
                       lng: float | None = Query(default=None, ge=-180, le=180),
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    selected_city = city or user.city
    query = select(Restaurant).where(Restaurant.city.ilike(selected_city))
    if cuisine:
        query = query.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        query = query.where(Restaurant.rating >= min_rating)
    if q:
        query = query.where(Restaurant.name.ilike(f"%{q.strip()}%"))
    candidates = db.scalars(query.order_by(Restaurant.rating.desc(), Restaurant.id)).all()
    output = []
    for restaurant in candidates:
        dish_query = select(Dish).where(Dish.restaurant_id == restaurant.id)
        if max_price is not None:
            dish_query = dish_query.where(Dish.price <= max_price)
        dishes = db.scalars(dish_query).all()
        if diet:
            dishes = [d for d in dishes if diet_allows(diet, d)]
        dishes = [d for d in dishes if not any(a and any(a in str(c).casefold() or str(c).casefold() in a
                                                           for c in d.allergens)
                                               for a in (str(x).casefold() for x in user.allergens))]
        if not dishes:
            continue
        distance_mins = 0
        if lat is not None and lng is not None:
            from app.commerce.service import haversine_km
            from math import ceil
            distance_mins = ceil(haversine_km(lat, lng, restaurant.lat, restaurant.lng) /
                                 get_settings().delivery_speed_kmh * 60)
        output.append({"id": restaurant.id, "name": restaurant.name, "city": restaurant.city,
                       "cuisine": restaurant.cuisine, "description": restaurant.description,
                       "rating": restaurant.rating, "is_open": restaurant.is_open,
                       "price_band": restaurant.price_band,
                       "eta_minutes": max(d.prep_minutes for d in dishes) + distance_mins})
    return output


@router.get("/restaurants/{restaurant_id}")
def restaurant_details(restaurant_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(404, "Restaurant not found")
    return {"id": restaurant.id, "name": restaurant.name, "city": restaurant.city,
            "cuisine": restaurant.cuisine, "description": restaurant.description,
            "lat": restaurant.lat, "lng": restaurant.lng, "rating": restaurant.rating,
            "open_hours": restaurant.open_hours, "is_open": restaurant.is_open,
            "price_band": restaurant.price_band}


@router.get("/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, diet: str | None = None, max_price: int | None = Query(default=None, ge=1),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    if db.get(Restaurant, restaurant_id) is None:
        raise HTTPException(404, "Restaurant not found")
    query = select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)
    if max_price is not None:
        query = query.where(Dish.price <= max_price)
    dishes = db.scalars(query).all()
    selected_diet = diet or user.diet
    dishes = [d for d in dishes if diet_allows(selected_diet, d) and not any(
        a and any(a in str(c).casefold() or str(c).casefold() in a for c in d.allergens)
        for a in (str(x).casefold() for x in user.allergens))]
    return [{"id": d.id, "restaurant_id": d.restaurant_id, "name": d.name, "veg_type": d.veg_type,
             "jain_friendly": d.jain_friendly, "spice_level": d.spice_level, "allergens": d.allergens,
             "price": d.price, "prep_minutes": d.prep_minutes, "rating": d.rating} for d in dishes]


@router.post("/cart/items")
def add_to_cart(payload: CartAddIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    dish = db.get(Dish, payload.dish_id)
    if dish is None:
        raise HTTPException(404, "Dish not found")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if not restaurant.is_open:
        raise HTTPException(409, "This restaurant is closed and cannot accept orders")
    violations = []
    if not diet_allows(user.diet, dish):
        violations.append(f"dish violates {user.diet} diet")
    declared = [str(a).casefold() for a in user.allergens]
    if any(a and any(a in str(c).casefold() or str(c).casefold() in a for c in dish.allergens) for a in declared):
        violations.append("dish contains an allergen from your profile")
    if violations:
        raise HTTPException(409, {"message": "Dish cannot be added", "violations": violations})
    cart = get_cart(db, user)
    current_rows = db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all()
    if current_rows:
        existing_dishes = db.scalars(select(Dish).join(CartItem, CartItem.dish_id == Dish.id)
                                     .where(CartItem.cart_id == cart.id)).all()
        if any(d.restaurant_id != dish.restaurant_id for d in existing_dishes):
            raise HTTPException(409, "A cart can contain dishes from only one restaurant")
    item = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id))
    if item:
        item.quantity += payload.quantity
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=payload.quantity))
    db.flush()
    total = sum(d.price * it.quantity for it, d, _ in cart_rows(db, cart))
    if total > user.budget:
        db.rollback()
        raise HTTPException(409, {"message": "Adding this dish exceeds your profile budget", "total": total, "budget": user.budget})
    invalidate_confirmation(db, cart.id)
    db.commit()
    return cart_view(db, user, cart)


@router.get("/cart", response_model=CartOut)
def view_cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    cart = get_cart(db, user)
    db.commit()
    return cart_view(db, user, cart)


@router.patch("/cart/items/{dish_id}")
def change_cart_item(dish_id: str, payload: CartQuantityIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cart = get_cart(db, user)
    item = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id))
    if item is None:
        raise HTTPException(404, "Dish is not in your cart")
    dish = db.get(Dish, dish_id)
    if payload.quantity == 0:
        db.delete(item)
    else:
        restaurant = db.get(Restaurant, dish.restaurant_id)
        if not restaurant.is_open:
            raise HTTPException(409, "This restaurant is closed and cannot accept orders")
        violations = dish_violations(user, dish)
        if violations:
            raise HTTPException(409, {"message": "Dish cannot remain in your cart", "violations": violations})
        item.quantity = payload.quantity
        total = sum(d.price * it.quantity for it, d, _ in cart_rows(db, cart))
        if total > user.budget:
            db.rollback()
            raise HTTPException(409, {"message": "Changing this quantity exceeds your profile budget",
                                      "total": total, "budget": user.budget})
    invalidate_confirmation(db, cart.id)
    db.commit()
    return cart_view(db, user, cart)


@router.put("/cart/address")
def set_cart_address(payload: CartAddressIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if payload.address_id is not None and db.scalar(select(Address.id).where(Address.id == payload.address_id,
                                                                              Address.user_id == user.id)) is None:
        raise HTTPException(404, "Delivery address not found")
    cart = get_cart(db, user)
    cart.delivery_address_id = payload.address_id
    invalidate_confirmation(db, cart.id)
    db.commit()
    return {"address_id": cart.delivery_address_id}


@router.post("/cart/preview")
def preview_order(payload: PreviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cart = get_cart(db, user)
    address_id = payload.address_id if payload.address_id is not None else cart.delivery_address_id
    return make_preview(db, user, cart, address_id)


@router.post("/orders")
def place_order(payload: PlaceOrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cart = get_cart(db, user)
    order = create_order(db, user, cart, payload.confirmation_id, payload.confirm_high_value)
    return {"order_id": order.id, "status": order.status, "total": order.total,
            "eta_minutes": order.eta_minutes, "items": order.items_snapshot}


@router.get("/orders")
def list_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc())).all()
    return [{"order_id": o.id, "status": o.status, "total": o.total, "eta_minutes": o.eta_minutes,
             "items": o.items_snapshot, "created_at": o.created_at.isoformat()} for o in orders]


@router.get("/orders/{order_id}")
def track_order(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if order is None:
        raise HTTPException(404, "Order not found")
    return {"order_id": order.id, "status": order.status, "total": order.total,
            "eta_minutes": order.eta_minutes, "items": order.items_snapshot}


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if order is None:
        raise HTTPException(404, "Order not found")
    if order.status not in {"PLACED", "ACCEPTED"}:
        raise HTTPException(409, f"Order in {order.status} status cannot be cancelled")
    order.status = "CANCELLED"
    db.commit()
    return {"order_id": order.id, "status": order.status}


@router.post("/admin/orders/{order_id}/advance")
def advance_order(order_id: str, simulator_key: str | None = Header(default=None, alias="X-Simulator-Key"), db: Session = Depends(get_db)):
    """Deterministic simulator, disabled unless a private key is configured."""
    from hmac import compare_digest
    configured_key = get_settings().simulator_key
    if not configured_key or simulator_key is None or not compare_digest(simulator_key, configured_key):
        raise HTTPException(404, "Not found")
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    states = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    if order.status not in states[:-1]:
        raise HTTPException(409, f"Cannot advance order from {order.status}")
    order.status = states[states.index(order.status) + 1]
    db.commit()
    return {"order_id": order.id, "status": order.status}
