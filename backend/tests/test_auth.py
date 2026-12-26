import os
import asyncio
import httpx

os.environ.setdefault("JWT_SECRET", "test-only-secret-key-longer-than-thirty-two-characters")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_auth.db")

from app.db.session import Base, engine
from app.main import app


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def request(method, path, **kwargs):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, path, **kwargs)
    return asyncio.run(send())


def test_evaluation_token_contract_and_user_profile():
    response = request("POST", "/api/eval/token", json={"diet": "veg", "allergens": ["peanut"],
                                                          "city": "Bengaluru", "budget": 500})
    assert response.status_code == 200
    token = response.json()["token"]
    profile = request("GET", "/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert profile.json()["diet"] == "veg"
    assert profile.json()["allergens"] == ["peanut"]


def test_signup_login_profile_and_address_are_authenticated():
    signup = request("POST", "/api/auth/signup", json={"email": "a@example.com", "password": "secure-password-1",
                                                         "diet": "jain", "allergens": [], "city": "Pune", "budget": 700})
    assert signup.status_code == 201
    token = signup.json()["token"]
    assert request("POST", "/api/auth/login", json={"email": "a@example.com", "password": "wrong-password"}).status_code == 401
    login = request("POST", "/api/auth/login", json={"email": "a@example.com", "password": "secure-password-1"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {token}"}
    assert request("PATCH", "/api/profile", headers=headers, json={"budget": 600}).json()["budget"] == 600
    remembered = request("PATCH", "/api/profile", headers=headers,
                         json={"personalization_enabled": True, "favorite_cuisines": ["Italian", "Italian"]})
    assert remembered.json()["personalization_enabled"] is True
    assert remembered.json()["favorite_cuisines"] == ["Italian"]
    forgotten = request("PATCH", "/api/profile", headers=headers, json={"personalization_enabled": False})
    assert forgotten.json()["favorite_cuisines"] == []
    address = request("POST", "/api/addresses", headers=headers, json={"line": "12 Main Road", "city": "Pune", "is_default": True})
    assert address.status_code == 201
    assert request("GET", "/api/addresses", headers=headers).json()[0]["city"] == "Pune"
    assert request("GET", "/api/auth/me").status_code == 401


def test_evaluation_rejects_unknown_diet():
    response = request("POST", "/api/eval/token", json={"diet": "anything", "allergens": [], "city": "Delhi", "budget": 300})
    assert response.status_code == 422
