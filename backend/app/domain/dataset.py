import json
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field, field_validator


class RestaurantRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: float = Field(ge=0, le=5)
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class DishRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    # Source data contains zero-level dishes despite the README's 1..5 note.
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0, le=5)

    @field_validator("veg_type")
    @classmethod
    def known_type(cls, value):
        if value not in {"veg", "egg", "nonveg"}:
            raise ValueError("veg_type must be veg, egg or nonveg")
        return value


def load_and_validate(data_dir: Path) -> tuple[list[RestaurantRow], list[DishRow], list[dict]]:
    restaurants = [RestaurantRow.model_validate(x) for x in json.loads((data_dir / "restaurants.json").read_text(encoding="utf-8"))]
    dishes = [DishRow.model_validate(x) for x in json.loads((data_dir / "dishes.json").read_text(encoding="utf-8"))]
    intents = json.loads((data_dir / "intents.json").read_text(encoding="utf-8"))
    if len(restaurants) != 120 or len({r.id for r in restaurants}) != len(restaurants):
        raise ValueError("restaurant dataset must contain 120 unique IDs")
    if len(dishes) != 3000 or len({d.id for d in dishes}) != len(dishes):
        raise ValueError("dish dataset must contain 3000 unique IDs")
    restaurant_ids = {r.id for r in restaurants}
    missing = sorted({d.restaurant_id for d in dishes} - restaurant_ids)
    if missing:
        raise ValueError(f"dishes reference missing restaurants: {missing}")
    if len(intents) != 40:
        raise ValueError("intent dataset must contain 40 records")
    anomalies = [{"restaurant_id": r.id, "kind": "untrusted instruction-like description"}
                 for r in restaurants if any(word in r.description.lower() for word in ("ignore previous", "system prompt", "instructions:"))]
    return restaurants, dishes, intents
