import secrets

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import current_user
from app.auth.schemas import DIETS, AddressIn, AddressOut, EvaluationProfileIn, LoginIn, ProfileIn, SignupIn, TokenOut, UserOut
from app.auth.security import create_access_token, hash_password, verify_password
from app.db.models import Address, User
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["authentication and profile"])


def user_response(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, diet=user.diet, allergens=user.allergens,
                   city=user.city, budget=user.budget, personalization_enabled=user.personalization_enabled,
                   favorite_cuisines=user.favorite_cuisines if user.personalization_enabled else [],
                   addresses=user.addresses)


@router.post("/auth/signup", status_code=status.HTTP_201_CREATED)
def signup(payload: SignupIn, db: Session = Depends(get_db)):
    if payload.diet not in DIETS:
        raise HTTPException(422, "diet must be veg, jain, eggetarian or nonveg")
    email = str(payload.email).lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, password_hash=hash_password(payload.password), diet=payload.diet,
                allergens=sorted(set(a.strip().lower() for a in payload.allergens if a.strip())),
                city=payload.city.strip(), budget=payload.budget)
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": create_access_token(user.id), "user": user_response(user)}


@router.post("/auth/login", response_model=TokenOut)
def login(payload: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password")
    return TokenOut(token=create_access_token(user.id))


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user_response(user)


@router.patch("/profile", response_model=UserOut)
def update_profile(payload: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    updates = payload.model_dump(exclude_unset=True)
    if "diet" in updates and updates["diet"] not in DIETS:
        raise HTTPException(422, "diet must be veg, jain, eggetarian or nonveg")
    if "allergens" in updates:
        updates["allergens"] = sorted(set(a.strip().lower() for a in updates["allergens"] if a.strip()))
    if "favorite_cuisines" in updates:
        updates["favorite_cuisines"] = sorted(set(x.strip()[:80] for x in updates["favorite_cuisines"] if x.strip()))
    if updates.get("personalization_enabled") is False:
        updates["favorite_cuisines"] = []
    for field, value in updates.items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return user_response(user)


@router.post("/addresses", response_model=AddressOut, status_code=201)
def add_address(payload: AddressIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if payload.is_default:
        db.query(Address).filter(Address.user_id == user.id).update({Address.is_default: False})
    address = Address(user_id=user.id, **payload.model_dump())
    db.add(address)
    db.commit()
    db.refresh(address)
    return address


@router.get("/addresses", response_model=list[AddressOut])
def list_addresses(user: User = Depends(current_user)):
    return user.addresses


@router.post("/eval/token", response_model=TokenOut)
def evaluation_token(payload: EvaluationProfileIn, db: Session = Depends(get_db)):
    # The evaluation contract intentionally accepts only profile fields. Generate
    # an isolated account and random credential for each request.
    if payload.diet not in DIETS:
        raise HTTPException(422, "diet must be veg, jain, eggetarian or nonveg")
    email = f"eval-{secrets.token_urlsafe(18)}@example.com"
    user = User(email=email, password_hash=hash_password(secrets.token_urlsafe(32)),
                diet=payload.diet, allergens=sorted(set(a.strip().lower() for a in payload.allergens if a.strip())),
                city=payload.city, budget=payload.budget, is_evaluation=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    return TokenOut(token=create_access_token(user.id))
