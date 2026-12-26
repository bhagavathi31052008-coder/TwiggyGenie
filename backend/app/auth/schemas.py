from pydantic import BaseModel, ConfigDict, EmailStr, Field

DIETS = {"veg", "jain", "eggetarian", "nonveg"}


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    diet: str = "veg"
    allergens: list[str] = []
    city: str = Field(min_length=1, max_length=80)
    budget: int = Field(default=500, ge=1, le=100000)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class EvaluationProfileIn(BaseModel):
    diet: str = "veg"
    allergens: list[str] = []
    city: str = Field(min_length=1, max_length=80)
    budget: int = Field(default=500, ge=1, le=100000)


class ProfileIn(BaseModel):
    diet: str | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, min_length=1, max_length=80)
    budget: int | None = Field(default=None, ge=1, le=100000)
    personalization_enabled: bool | None = None
    favorite_cuisines: list[str] | None = Field(default=None, max_length=12)


class AddressIn(BaseModel):
    label: str = Field(default="Home", max_length=80)
    line: str = Field(min_length=3, max_length=500)
    city: str = Field(min_length=1, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    is_default: bool = False


class AddressOut(AddressIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class UserOut(BaseModel):
    id: int
    email: EmailStr
    diet: str
    allergens: list[str]
    city: str
    budget: int
    personalization_enabled: bool = False
    favorite_cuisines: list[str] = []
    addresses: list[AddressOut]


class TokenOut(BaseModel):
    token: str
