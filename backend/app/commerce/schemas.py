from pydantic import BaseModel, Field


class CartAddIn(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=50)


class CartQuantityIn(BaseModel):
    quantity: int = Field(ge=0, le=50)


class CartAddressIn(BaseModel):
    address_id: int | None


class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    rating: float
    is_open: bool
    price_band: int
    eta_minutes: int | None = None


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int | None = None


class CartOut(BaseModel):
    items: list[dict]
    total: int
    budget: int
    within_budget: bool
    delivery_city: str


class PreviewIn(BaseModel):
    address_id: int | None = None


class PlaceOrderIn(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False
