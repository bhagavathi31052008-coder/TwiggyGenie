"""Natural-language intent parsing for the Twiggy Genie local planner.

The parser turns a raw user message into a structured :class:`Intent` describing
dietary/cuisine/spice/budget/count/quantity constraints plus whether the user
wants a *list* of recommendations or to *order/add* something. It is deliberately
free of MCP calls so it can be unit-tested in isolation.

Dish/restaurant hints are resolved from the live catalogue database when a
session is supplied (authoritative, not keyword guessing); a small keyword table
is used only as a fallback when no database is available.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

_CITIES = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru",
    "mumbai": "Mumbai", "delhi": "Delhi", "hyderabad": "Hyderabad",
    "pune": "Pune", "chennai": "Chennai",
}

_CUISINES = [
    "south indian", "north indian", "chinese", "italian", "mexican", "indian",
    "street food", "healthy", "seafood", "biriyani", "biryani", "desserts",
    "juices", "sandwich", "burger", "pizza",
]

_ALLERGEN_WORDS = {
    "peanut": "peanut", "peanuts": "peanut",
    "dairy": "dairy", "milk": "dairy", "cream": "dairy", "butter": "dairy",
    "cheese": "dairy", " paneer": "dairy",
    "gluten": "gluten", "wheat": "gluten", "flour": "gluten",
    "tree nut": "tree_nut", "tree_nut": "tree_nut", "nuts": "tree_nut", "nut": "tree_nut",
    "soy": "soy", "soya": "soy",
    "shellfish": "shellfish", "crustacean": "shellfish",
    "egg": "egg", "eggs": "egg",
    "sesame": "sesame",
}

_DIET_VEG = {"vegetarian", "veg", "vegan", "pure veg", "meatless"}
_DIET_NONVEG = {"nonveg", "non-veg", "non vegetarian", "non-vegetarian", "meat", "meaty", "chicken", "meats"}
_DIET_JAIN = {"jain"}
_DIET_EGG = {"egg"}

_STRONG_DISH_WORDS = {
    "biryani", "dosa", "idli", "curry", "paneer", "prawn", "shrimp", "fish",
    "rice", "fried rice", "thali", "samosa", "naan", "roti", "paratha", "biriyani",
    "kebab", "tikka", "momo", "dumpling", "burger", "pizza", "pasta", "sandwich",
    "noodles", "momos", "spring roll", "cake", "dessert", "ice cream", "juice",
    "lassi", "sambar", "rasam", "dal", "samosa", "pakora", "samosa",
}

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}

_COUNT_NOUNS = {"options", "option", "dishes", "dish", "recommendations", "recommendation",
                "choices", "choice", "items", "suggestions", "kinds", "types", "results",
                "places", "restaurants", "menus"}

_QUANTITY_NOUNS = {"pcs", "pc", "pieces", "plates", "servings", "servings", "people",
                  "portions", "of", "units", "counts"}


def _numbers_in(text: str) -> list[tuple[int, int]]:
    """Return (value, start) for number words and digits in text."""
    out: list[tuple[int, int]] = []
    for word, val in _NUMBER_WORDS.items():
        for m in re.finditer(rf"\b{word}\b", text):
            out.append((val, m.start()))
    for m in re.finditer(r"\b(\d{1,2})\b", text):
        out.append((int(m.group(1)), m.start()))
    out.sort(key=lambda x: x[1])
    return out


def _first_number_near(text: str, keywords: list[str], window: int = 40) -> int | None:
    for kw in keywords:
        m = re.search(rf"{kw}", text, re.I)
        if not m:
            continue
        for val, pos in _numbers_in(text):
            if abs(pos - m.start()) <= window:
                return val
    return None


# ---------------------------------------------------------------------------
# Intent
# ---------------------------------------------------------------------------

@dataclass
class Intent:
    kind: str = "unknown"                     # order|list|restaurants|cart_adjust|swap|cart_view|preview|track|cancel|confirm|clarify|unknown
    diet: str | None = None
    jain: bool = False
    allergens: list[str] = field(default_factory=list)
    cuisine: str | None = None
    spice_min: int | None = None
    spice_max: int | None = None
    max_price: int | None = None            # explicit per-item cap (or budget cap)
    budget_capped: bool = False             # True when "within/budget" used without a number
    count: int | None = None                # recommended items (options)
    quantity: int | None = None             # items to order/add
    city: str | None = None
    restaurant: str | None = None
    dish_hint: str | None = None            # text naming a specific dish
    eta_minutes: int | None = None
    reference: str | None = None            # "first"/"second"/"that"/"more"/"another"/"last"
    order_verb: bool = False
    list_verb: bool = False
    wants_restaurants: bool = False
    wants_cart: bool = False
    wants_preview: bool = False
    wants_track: bool = False
    wants_cancel: bool = False
    wants_swap: bool = False
    explicit_confirm: bool = False
    high_value_confirm: bool = False
    raw: str = ""

    @property
    def is_order(self) -> bool:
        return self.kind == "order"


# ---------------------------------------------------------------------------
# Detection helpers
# ---------------------------------------------------------------------------

def _detect_diet(text: str, profile_diet: str | None) -> tuple[str | None, bool]:
    low = text.casefold()
    jain = bool(re.search(r"\bjain\b", low))
    if jain:
        return "jain", True
    if re.search(r"\b(vegetarian|veg|vegan|meatless|pure veg)\b", low) and not re.search(r"\bnon-?veg\b", low):
        return "veg", False
    if re.search(r"\b(non-?veg|nonvegetarian|meat|chicken|meaty)\b", low):
        return "nonveg", False
    if re.search(r"\b egg(s)?\b", low):
        return "egg", False
    return profile_diet, False


def _detect_allergens(text: str, profile_allergens: list[str]) -> list[str]:
    low = text.casefold()
    found: set[str] = set()
    for word, token in _ALLERGEN_WORDS.items():
        if re.search(rf"\b{re.escape(word.strip())}\b", low):
            found.add(token)
    for a in profile_allergens or []:
        found.add(str(a).strip().lower())
    return sorted(found)


def _detect_spice(text: str) -> tuple[int | None, int | None]:
    low = text.casefold()
    # "less spicy" / mild must be checked before generic "spicy"
    if re.search(r"\b(less spicy|not spicy|mild|slightly mild|sweet)\b", low):
        return None, 2
    if re.search(r"\b(extra spicy|very spicy|spicy|hot)\b", low):
        return 3, None
    return None, None


def _detect_price(text: str) -> tuple[int | None, bool]:
    low = text.casefold()
    m = re.search(r"(?:under|below|less than|max(?:imum)?|within|budget of|up to|rs\.?\s*|₹)\s*₹?\s*(\d{2,5})", low)
    if m:
        return int(m.group(1)), False
    if re.search(r"\b(my budget|within my budget|on a budget|budget)\b", low):
        return None, True
    return None, False


def _detect_eta(text: str) -> int | None:
    m = re.search(r"(?:within|in|arrives?\s+in|deliver(?:y)?\s+in)\s*(\d{1,3})\s*(minutes|mins|minutes?|hrs?|hours?)", text, re.I)
    if m:
        val = int(m.group(1))
        unit = m.group(2).casefold()
        return val * 60 if unit.startswith("hr") else val
    return None


def _detect_count(text: str) -> int | None:
    # "three options/dishes/recommendations", "show me three", "recommend three"
    m = re.search(rf"\b(one|two|three|four|five|six|seven|eight|nine|ten|\d{{1,2}})\s+({'|'.join(sorted(_COUNT_NOUNS, key=len, reverse=True))})\b", text, re.I)
    if m:
        tok = m.group(1).casefold()
        val = int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
        return val
    m = re.search(rf"\b(recommend|suggest|show me|find me)\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d{{1,2}})\b", text, re.I)
    if m:
        tok = m.group(2).casefold()
        return int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
    return None


def _detect_quantity(text: str) -> int | None:
    # "for two", "order 10", "make it two", "10 pcs", "two plates"
    m = re.search(r"\bfor\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b", text, re.I)
    if m:
        tok = m.group(1).casefold()
        return int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
    m = re.search(r"\b(make it|order|add|get)\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b", text, re.I)
    if m:
        tok = m.group(2).casefold()
        return int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
    m = re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\s*(?:pcs|pieces|plates|servings|portions|people)\b", text, re.I)
    if m:
        tok = m.group(1).casefold()
        return int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
    return None


def _detect_reference(text: str) -> str | None:
    low = text.casefold()
    if re.search(r"\b(show me more|more options|something else|another|another one|next one)\b", low):
        return "more"
    if re.search(r"\b(the last one|the last|that one|the one you (?:mentioned|suggested|recommended)|add that|add it|add this|the one above)\b", low):
        return "that"
    m = re.search(r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\b", low)
    if m and re.search(r"\b(one|option|dish|result|recommendation|item|pick)\b", low):
        return m.group(1).casefold()
    return None


_STRONG_ORDER_VERBS = re.compile(r"\b(order|ordering|buy|purchase|place order|place an order|get me|treat me|grab|add to cart|add it|add this|i'?ll take|i will take|let'?s order)\b", re.I)
_STRONG_LIST_VERBS = re.compile(
    r"\b(recommend|suggest|find me|show me|what can|browse|discover|options|restaurants?|menu|ideas?|things?|"
    r"what would you|what do you have|any (?:food|thing|recommendation))\b", re.I)
_I_WANT = re.compile(r"\b(i want|i'd like|id like|i would like|i crave|i feel like)\b", re.I)


def _mentions_dish(text: str, dish_hint: str | None) -> bool:
    if dish_hint:
        return True
    low = text.casefold()
    return any(re.search(rf"\b{re.escape(w)}\b", low) for w in _STRONG_DISH_WORDS)


def _catalog_names(db) -> tuple[list[str], list[str]]:
    """Fetch all dish and restaurant names once for hint resolution."""
    from sqlalchemy import select
    from app.db.models import Dish, Restaurant
    dish_names = list(db.execute(select(Dish.name)).scalars().all())
    rest_names = list(db.execute(select(Restaurant.name)).scalars().all())
    return dish_names, rest_names


def _match_hint(names: list[str], low: str) -> str | None:
    """Longest catalogue name appearing in text (latest position wins ties)."""
    best, best_key = None, (0, -1)
    for name in names:
        if not name:
            continue
        idx = low.find(name.casefold())
        if idx != -1 and (len(name), idx) > best_key:
            best, best_key = name, (len(name), idx)
    return best


def parse_intent(text: str, user: Any, db=None) -> Intent:
    low = text.casefold()
    intent = Intent(raw=text)

    diet, jain = _detect_diet(low, getattr(user, "diet", None))
    intent.diet = diet
    intent.jain = jain
    intent.allergens = _detect_allergens(low, list(getattr(user, "allergens", None) or []))

    # cuisine (handle plurals like "biryanis")
    for c in sorted(_CUISINES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(c)}s?\b", low):
            intent.cuisine = "Biryani" if c in ("biriyani", "biryani") else c.title()
            break

    spice_min, spice_max = _detect_spice(low)
    intent.spice_min, intent.spice_max = spice_min, spice_max

    price, budget_capped = _detect_price(low)
    intent.max_price, intent.budget_capped = price, budget_capped
    if budget_capped and intent.max_price is None:
        intent.max_price = getattr(user, "budget", None)

    intent.eta_minutes = _detect_eta(low)
    intent.count = _detect_count(low)
    intent.quantity = _detect_quantity(low)
    intent.reference = _detect_reference(low)
    intent.city = next((_CITIES[c] for c in _CITIES if re.search(rf"\b{re.escape(c)}\b", low)), None)

    # Resolve dish/restaurant hints from the live catalogue (single fetch).
    dish_names: list[str] = []
    rest_names: list[str] = []
    if db is not None:
        dish_names, rest_names = _catalog_names(db)
    intent.restaurant = _match_hint(rest_names, low)
    intent.dish_hint = _match_hint(dish_names, low)

    intent.order_verb = bool(_STRONG_ORDER_VERBS.search(low))
    intent.list_verb = bool(_STRONG_LIST_VERBS.search(low))
    intent.wants_restaurants = bool(re.search(r"\brestaurants?\b", low)) and not re.search(r"\bdish|menu\b", low)
    intent.wants_cart = bool(re.search(r"\b(cart|basket|my order total|what'?s? in my cart|how much is (?:my )?(?:cart|it)|total)\b", low))
    intent.wants_preview = bool(re.search(r"\b(preview|review (?:the )?(?:order|my cart)|show me (?:the )?order)\b", low))
    intent.wants_track = bool(re.search(r"\b(track(?:ing)?(?:\s+(?:my\s+)?order)?|order\s+status|status\s+of\s+(?:my\s+)?order|where\s+(?:is|are)\s+(?:my\s+)?order|where['’]?s\s+(?:my\s+)?order)\b", low))
    intent.wants_cancel = bool(re.search(r"\b(cancel|cancellation)\s+(?:(?:my|the)\s+)?order\b", low))
    intent.wants_swap = bool(re.search(r"\bswap\b", low))
    intent.explicit_confirm = bool(re.search(r"^\s*(yes|confirm(?:ed)?|go ahead|place it|do it|i approve|looks good|sounds good|that works)\b", low))
    intent.high_value_confirm = bool(re.search(r"\b(confirm|approve)\b.*(high.?value|over\s*2000|above\s*2000|₹\s*2,?000)", low))

    # ---- classify ----
    diet_override = bool(intent.diet) and intent.diet != getattr(user, "diet", None)
    mentions_dish = intent.dish_hint is not None or _mentions_dish(low, intent.dish_hint)
    has_constraints = bool(
        diet_override
        or intent.cuisine
        or intent.spice_min is not None
        or intent.spice_max is not None
        or intent.max_price is not None
        or intent.allergens
        or intent.count
        or intent.quantity
        or intent.eta_minutes
        or intent.restaurant
        or intent.dish_hint
    )

    if intent.wants_swap and not intent.list_verb:
        intent.kind = "swap"
    elif intent.wants_track:
        intent.kind = "track"
    elif intent.wants_cancel:
        intent.kind = "cancel"
    elif intent.wants_preview and not intent.order_verb and not intent.list_verb:
        intent.kind = "preview"
    elif intent.wants_cart and not intent.order_verb and not intent.list_verb:
        intent.kind = "cart_view"
    elif intent.reference and not intent.order_verb and not intent.list_verb and not intent.quantity and not intent.dish_hint:
        intent.kind = "reference"
    elif intent.order_verb:
        intent.kind = "order"
    elif intent.list_verb:
        intent.kind = "list"
    elif intent.quantity and not intent.count:
        # bare quantity ("make it two", "order 10"): order if a dish/constraints exist, else cart adjust
        qty_signal = intent.dish_hint or intent.cuisine or intent.max_price is not None or bool(intent.allergens) or diet_override
        intent.kind = "order" if qty_signal else "cart_adjust"
    elif intent.dish_hint and (intent.order_verb or _I_WANT.search(low) or re.search(r"\b(get|create|make|order)\b", low)):
        intent.kind = "order"
    elif intent.wants_restaurants:
        intent.kind = "restaurants"
    elif intent.count and intent.count > 1 and not intent.quantity:
        intent.kind = "list"
    elif _I_WANT.search(low) and not intent.quantity and intent.count is None:
        # "I want <dish>" -> order; "I want <general>" -> discovery
        intent.kind = "order" if mentions_dish else "list"
    elif has_constraints or intent.dish_hint or intent.cuisine or diet_override:
        # descriptive constrained request with no list verb: order a suitable item (preserves prior behaviour)
        intent.kind = "order"
    else:
        intent.kind = "clarify"

    # explicit confirmation only meaningful when a preview is pending (handled by caller)
    return intent
