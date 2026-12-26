import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.models import Cart, User

BACKEND = Path(__file__).resolve().parents[1]
JWT_SECRET = "test-only-secret-key-longer-than-thirty-two-characters"


def run_alembic(db_path, revision="head"):
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["JWT_SECRET"] = JWT_SECRET
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", revision],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
    )


def upgrade(db_path, revision="head"):
    result = run_alembic(db_path, revision)
    assert result.returncode == 0, result.stderr


def engine_for(db_path):
    return create_engine(f"sqlite:///{db_path}")


def add_user_and_carts(db_path, count):
    engine = engine_for(db_path)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        user = User(
            email=f"cart-{db_path.stem}@example.com",
            password_hash="test-hash",
            diet="veg",
            city="Bengaluru",
            budget=500,
        )
        db.add(user)
        db.commit()
        user_id = user.id
        for _ in range(count):
            db.add(Cart(user_id=user_id))
        db.commit()
        return user_id


def test_fresh_head_enforces_one_cart_per_user(tmp_path):
    db_path = tmp_path / "fresh.db"
    upgrade(db_path)
    user_id = add_user_and_carts(db_path, 1)
    engine = engine_for(db_path)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Cart(user_id=user_id))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(Cart).where(Cart.user_id == user_id)) == 1


def test_migration_repairs_legacy_non_unique_cart_index(tmp_path):
    db_path = tmp_path / "legacy.db"
    upgrade(db_path, "c61d09a4f2b1")
    engine = engine_for(db_path)
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX ix_carts_user_id"))
    user_id = add_user_and_carts(db_path, 1)
    upgrade(db_path)
    engine = engine_for(db_path)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Cart(user_id=user_id))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_migration_refuses_duplicate_carts_without_deleting_them(tmp_path):
    db_path = tmp_path / "duplicates.db"
    upgrade(db_path, "c61d09a4f2b1")
    engine = engine_for(db_path)
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX ix_carts_user_id"))
    user_id = add_user_and_carts(db_path, 2)
    result = run_alembic(db_path)
    assert result.returncode != 0
    assert "duplicate" in result.stderr.lower()
    with engine.connect() as connection:
        assert connection.execute(
            select(func.count()).select_from(Cart).where(Cart.user_id == user_id)
        ).scalar_one() == 2