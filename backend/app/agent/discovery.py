"""Discovery, recommendation formatting and follow-up resolution for the local planner.

All catalogue data comes from the live MCP tools (never invented). Recommendations
are ranked, filtered by the authenticated profile and the explicit request, and can
be referenced later in the conversation by number ("the second one") or refined
("show me more", "show me spicy options").
"""
from __future__ import annotations

import re
from typing import Any

from app.agent.intent import Intent

_MAX_RESTAURANTS_SEARCHED = 24
_MAX_MENU_FETCHES = 24
_DEFAULT_COUNT = 3


# ---------------------------------------------------------------------------
# MCP call helper (mirrors agent.routes._call semantics)
# ---------------------------------------------------------------------------

async def acall_tool(mcp_client, name: str, arguments: dict, trace: list[dict]):
    result = await mcp_client.call_tool(name, arguments)
    value = result.structured_content
    if isinstance(value, dict) and set(value) == {"result"}:
        value = value["result"]
    if value is None:
        value = "\n".join(getattr(block, "text", "") for block in result.content)
    trace.append({"name": name, "arguments": arguments, "result": value, "is_error": result.is_error})
    return value, result.is_error


def _diet_for_mcp(intent: Intent, user) -> str:
    if intent.jain:
        return "jain"
    if intent.diet in {"veg", "nonveg", "eggetarian"}:
        return intent.diet
    return getattr(user, "diet", "veg")


def _profile_allergens(user) -> list[str]:
    return [str(a).strip().lower() for a in (getattr(user, "allergens", None) or []) if str(a).strip()]


def _build_filters(intent: Intent, user) -> dict:
    return {
        "query": intent.restaurant or None,
        "city": intent.city or getattr(user, "city", None),
        "cuisine": intent.cuisine,
        "diet": _diet_for_mcp(intent, user),
        "max_price": intent.max_price,
        "min_rating": None,
        "exclude_allergens": sorted(set(intent.allergens) | set(_profile_allergens(user))),
    }


def _menu_filters(restaurant_id: str, intent: Intent, user) -> dict:
    return {
        "restaurant_id": restaurant_id,
        "max_price": intent.max_price,
        "diet": _diet_for_mcp(intent, user),
        "exclude_allergens": sorted(set(intent.allergens) | set(_profile_allergens(user))),
    }


# ---------------------------------------------------------------------------
# Candidate collection
# ---------------------------------------------------------------------------

def _spice_ok(dish: dict, intent: Intent) -> bool:
    if intent.spice_min is not None and dish.get("spice_level", 0) < intent.spice_min:
        return False
    if intent.spice_max is not None and dish.get("spice_level", 0) > intent.spice_max:
        return False
    return True


async def _collect(mcp_client, intent: Intent, user, trace: list[dict],
                  exclude_ids: set[str] | None = None, relax: str | None = None):
    """Return (candidates, restaurants, empty_reason).

    relax, when set, drops one constraint at a time to diagnose empty results.
    """
    exclude_ids = exclude_ids or set()
    filters = _build_filters(intent, user)
    if relax == "spice":
        filters = dict(filters)
    restaurants, err = await acall_tool(mcp_client, "search_restaurants", {"filters": filters}, trace)
    if err:
        return [], [], "search failed"
    if not restaurants:
        return [], [], "no_restaurants"
    # For restaurant-discovery requests we stop here.
    if intent.wants_restaurants:
        return [], restaurants, None

    candidates: list[dict] = []
    fetches = 0
    for rest in restaurants[:_MAX_RESTAURANTS_SEARCHED]:
        if fetches >= _MAX_MENU_FETCHES:
            break
        menu, merr = await acall_tool(mcp_client, "get_menu", {"filters": _menu_filters(rest["id"], intent, user)}, trace)
        fetches += 1
        if merr or not menu:
            continue
        for d in menu:
            if d["id"] in exclude_ids:
                continue
            if intent.max_price is not None and d["price"] > intent.max_price:
                continue
            if not _spice_ok(d, intent):
                continue
            if relax == "price" and intent.max_price is not None and d["price"] > intent.max_price:
                continue
            candidates.append({
                "dish_id": d["id"], "name": d["name"], "restaurant_id": rest["id"],
                "restaurant": rest["name"], "cuisine": rest["cuisine"],
                "description": (rest.get("description") or "")[:300],
                "price": d["price"], "spice_level": d["spice_level"],
                "veg_type": d["veg_type"], "allergens": d.get("allergens", []),
                "rating": d["rating"], "prep_minutes": d["prep_minutes"],
                "restaurant_rating": rest.get("rating"),
            })
    if not candidates:
        # diagnose which constraint removed everything
        if intent.spice_min is not None or intent.spice_max is not None:
            # retry without spice
            alt = Intent(**{**intent.__dict__, "spice_min": None, "spice_max": None})
            c2, _, _ = await _collect(mcp_client, alt, user, trace, exclude_ids, relax=None)
            if c2:
                return c2, [], "spice"
        if intent.max_price is not None:
            return [], [], "price"
        if intent.cuisine:
            alt = Intent(**{**intent.__dict__, "cuisine": None})
            c2, _, _ = await _collect(mcp_client, alt, user, trace, exclude_ids, relax=None)
            if c2:
                return c2, [], "cuisine"
        if intent.city:
            alt = Intent(**{**intent.__dict__, "city": None})
            c2, _, _ = await _collect(mcp_client, alt, user, trace, exclude_ids, relax=None)
            if c2:
                return c2, [], "city"
        return [], [], "filters"
    return candidates, restaurants, None


def _rank(candidates: list[dict], intent: Intent) -> list[dict]:
    def key(c):
        cuisine_bonus = 1 if (intent.cuisine and c["cuisine"].casefold() == intent.cuisine.casefold()) else 0
        # prefer higher rating, then lower price, then cuisine match
        return (-c["rating"], c["price"], -cuisine_bonus)
    return sorted(candidates, key=key)


def _why(c: dict, intent: Intent) -> str:
    parts = []
    diet = "Jain" if intent.jain else ("Veg" if c["veg_type"] == "veg" else ("Egg" if c["veg_type"] == "egg" else "Non-veg"))
    parts.append(diet)
    sp = c["spice_level"]
    parts.append("Spicy" if sp >= 4 else ("Medium" if sp >= 2 else "Mild"))
    parts.append(f"₹{c['price']}")
    if intent.cuisine and c["cuisine"].casefold() == intent.cuisine.casefold():
        parts.append(c["cuisine"])
    parts.append(f"rated {c['rating']:g}")
    allergens = ", ".join(c.get("allergens", [])) or "none"
    parts.append(f"allergens: {allergens}")
    return " · ".join(parts)


def _format_recs(recs: list[dict], intent: Intent, user, intro: str | None = None) -> str:
    lines = []
    if intro:
        lines.append(intro)
    else:
        bits = []
        if intent.diet or intent.jain:
            bits.append("Jain" if intent.jain else f"{intent.diet} options")
        if intent.cuisine:
            bits.append(intent.cuisine)
        if intent.spice_min is not None:
            bits.append("spicy")
        elif intent.spice_max is not None:
            bits.append("mild")
        if intent.max_price is not None:
            bits.append(f"under ₹{intent.max_price}")
        if intent.city:
            bits.append(f"in {intent.city}")
        head = "Here " + ("are " if len(recs) > 1 else "is ") + " ".join(bits) + ":" if bits else "Here are some options:"
        lines.append(head)
    for i, c in enumerate(recs, 1):
        desc = (c.get("description") or "").strip()
        if len(desc) > 160:
            desc = desc[:157].rstrip() + "..."
        line = f"{i}. **{c['name']}** — {c['restaurant']} ({c['cuisine']}), ₹{c['price']}, spice {c['spice_level']}, rated {c['rating']:g}"
        allergens = ", ".join(c.get("allergens", [])) or "none listed"
        line += f"\n   Allergens: {allergens}"
        if desc:
            line += f"\n   _{desc}_"
        line += f"\n   Why it matches: {_why(c, intent)}"
        lines.append(line)
    lines.append("")
    if intent.count and len(recs) < intent.count:
        lines.append(f"I found {len(recs)} match{'es' if len(recs) != 1 else ''} that meet your criteria.")
    lines.append("Reply with a number to add a dish, or ask to compare, customize or show more.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Public discovery entry point (dish recommendations)
# ---------------------------------------------------------------------------

async def discover(mcp_client, intent: Intent, user, trace: list[dict],
                  prior_recs: list[dict] | None = None) -> tuple[str, list[dict], list[dict]]:
    """Return (reply, recs, restaurants). recs empty for restaurant-only listing."""
    prior_recs = prior_recs or []
    exclude = {c["dish_id"] for c in prior_recs} if intent.reference == "more" else set()

    # refinement of an existing recommendation list
    if intent.reference in {"that", "first", "second", "third", "fourth", "fifth"} and prior_recs:
        idx = _reference_index(intent.reference)
        if idx is not None and 0 <= idx < len(prior_recs):
            rec = prior_recs[idx]
            reply = (f"That's **{rec['name']}** from {rec['restaurant']} — ₹{rec['price']}, "
                     f"spice {rec['spice_level']}, rated {rec['rating']:g}.\n"
                     f"Say \"add it\" (or \"add the {intent.reference} one\") to put it in your cart.")
            return reply, [rec], []
        # "that" with no prior -> fall through to discovery

    if intent.reference == "more" and prior_recs:
        more, _, _ = await _collect(mcp_client, intent, user, trace, exclude_ids=exclude)
        if more:
            ranked = _rank(more, intent)[: _resolve_count(intent, len(prior_recs))]
            reply = _format_recs(ranked, intent, user, intro="Here are a few more:")
            return reply, ranked, []
        # no more with current filters; do not relax price or other constraints
        return "I've run through the options that match your current filters in this city. Try relaxing the spice level or price, or a different cuisine.", [], []

    # refinement of an existing list by new constraints (e.g. "show me spicy options")
    if prior_recs and (intent.spice_min is not None or intent.spice_max is not None or intent.max_price is not None or intent.cuisine):
        filtered = [c for c in prior_recs
                    if _spice_ok(c, intent)
                    and (intent.max_price is None or c["price"] <= intent.max_price)
                    and (not intent.cuisine or c["cuisine"].casefold() == intent.cuisine.casefold())]
        if filtered:
            ranked = _rank(filtered, intent)[: _resolve_count(intent, len(prior_recs))]
            reply = _format_recs(ranked, intent, user, intro="Filtered from your earlier suggestions:")
            return reply, ranked, []
        # nothing in prior matches; fall through to a fresh discovery with merged filters

    # fresh discovery
    candidates, restaurants, empty_reason = await _collect(mcp_client, intent, user, trace, exclude_ids=exclude)
    if intent.wants_restaurants:
        # restaurant listing
        recs = _rank_restaurants(restaurants, intent)[: _resolve_count(intent, 0)]
        reply = _format_restaurants(recs, intent, user)
        return reply, [], recs
    if not candidates:
        return _empty_reply(intent, user, empty_reason), [], []

    ranked = _rank(candidates, intent)
    count = _resolve_count(intent, 0)
    recs = ranked[:count]
    reply = _format_recs(recs, intent, user)
    return reply, recs, []


def _resolve_count(intent: Intent, fallback_hint: int) -> int:
    if intent.count:
        return max(1, min(intent.count, 10))
    if fallback_hint and fallback_hint > 1:
        return min(fallback_hint, 10)
    return _DEFAULT_COUNT


def _reference_index(reference: str) -> int | None:
    return {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}.get(reference)


def _rank_restaurants(restaurants: list[dict], intent: Intent) -> list[dict]:
    def key(r):
        return (-(r.get("rating") or 0),)
    return sorted(restaurants, key=key)


def _format_restaurants(recs: list[dict], intent: Intent, user) -> str:
    city = intent.city or getattr(user, "city", None)
    lines = [f"Here are restaurants in {city}:"]
    for i, r in enumerate(recs, 1):
        lines.append(f"{i}. **{r['name']}** — {r['cuisine']}, rating {r.get('rating'):g}, open: {r.get('is_open')}")
        desc = (r.get("description") or "").strip()
        if desc:
            lines.append(f"   _{desc[:200]}_")
    lines.append("")
    lines.append("Tell me a restaurant or dish and I'll pull up its menu and options.")
    return "\n".join(lines)


def _empty_reply(intent: Intent, user, reason: str) -> str:
    parts = []
    if intent.jain:
        parts.append("jain")
    if intent.diet:
        parts.append(intent.diet)
    if intent.cuisine:
        parts.append(intent.cuisine)
    if intent.spice_min is not None:
        parts.append(f"spice level >= {intent.spice_min}")
    elif intent.spice_max is not None:
        parts.append(f"spice level <= {intent.spice_max}")
    if intent.max_price is not None:
        parts.append(f"price <= ₹{intent.max_price}")
    if intent.city:
        parts.append(f"in {intent.city}")
    constraints = ", ".join(parts) if parts else "your criteria"
    hints = []
    if intent.spice_min is not None or intent.spice_max is not None:
        hints.append("loosen the spice level")
    if intent.max_price is not None:
        hints.append("raise the price limit")
    if intent.cuisine:
        hints.append("try a different cuisine")
    if intent.city:
        hints.append("try another city")
    if not hints:
        hints.append("adjust your dietary preferences")
    alt = " or ".join(hints)
    if reason == "filters":
        return (f"I couldn't find any {constraints} right now. Try to {alt} "
                f"and I'll search again. Your dietary profile and allergies are always respected.")
    return (f"I couldn't find any {constraints} right now ({reason}). Try to {alt} "
            f"and I'll search again.")


# ---------------------------------------------------------------------------
# Follow-up helpers (add a referenced recommendation)
# ---------------------------------------------------------------------------

def pick_recommendation(prior_recs: list[dict], reference: str | None, raw: str) -> dict | None:
    if not prior_recs:
        return None
    low = raw.casefold()
    if reference in {"that", "last"} or ("add" in low or "order" in low) and reference == "that":
        return prior_recs[-1]
    idx = _reference_index(reference) if reference else None
    if idx is not None and 0 <= idx < len(prior_recs):
        return prior_recs[idx]
    # numeric literal
    m = re.search(r"\b([1-9]|1[0-2])\b", low)
    if m and 1 <= int(m.group(1)) <= len(prior_recs):
        return prior_recs[int(m.group(1)) - 1]
    return prior_recs[-1] if ("add" in low or "order" in low or "get" in low) else None
