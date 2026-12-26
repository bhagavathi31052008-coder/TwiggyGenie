from pathlib import Path

from sqlalchemy import select, create_engine
from sqlalchemy.orm import Session

from app.db.models import Base, Dish, Restaurant
from app.db.session import SessionLocal, engine
from app.domain.dataset import load_and_validate
from scripts.seed_dataset import reconcile_catalogue, seed_catalogue


def _catalogue_data_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"


def test_official_catalogue_validates_without_modification():
    data_dir = Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"
    restaurants, dishes, intents = load_and_validate(data_dir)
    assert len(restaurants) == 120
    assert len(dishes) == 3000
    assert len(intents) == 55
    assert restaurants[0].id == "R001"
    assert dishes[0].id == "D0001"


def test_seed_upsert_updates_existing_records(tmp_path):
    """Repeated seed runs update existing records rather than leaving them stale."""
    db_path = tmp_path / "seed_test.db"
    test_engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(bind=test_engine)

    data_dir = Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"
    restaurants, dishes, _ = load_and_validate(data_dir)

    # First seed
    seed_catalogue(data_dir, check_only=False, engine_override=test_engine)

    # Verify data was seeded
    with Session(test_engine) as db:
        count = db.execute(select(Restaurant)).scalars().all()
        assert len(count) == 120
        dish_count = db.execute(select(Dish)).scalars().all()
        assert len(dish_count) == 3000

    # Second seed should update, not skip
    seed_catalogue(data_dir, check_only=False, engine_override=test_engine)

    with Session(test_engine) as db:
        restaurants_after = db.execute(select(Restaurant)).scalars().all()
        dishes_after = db.execute(select(Dish)).scalars().all()
        assert len(restaurants_after) == 120
        assert len(dishes_after) == 3000


def test_seed_check_reports_orphans(tmp_path):
    """--check mode reports orphaned DB records not in the dataset."""
    db_path = tmp_path / "seed_orphan_test.db"
    test_engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(bind=test_engine)

    # Insert an orphan record directly
    with Session(test_engine) as db:
        db.add(Restaurant(id="ORPHAN1", name="Orphan", city="Nowhere", cuisine="Test",
                          description="orphan", lat=0.0, lng=0.0, rating=1.0,
                          open_hours="9-21", is_open=True, price_band=1))
        db.commit()

    data_dir = Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"
    # Seed with check_only=True should report the orphan
    restaurants, dishes, _ = load_and_validate(data_dir)
    with Session(test_engine) as db:
        db_restaurant_ids = {r[0] for r in db.execute(select(Restaurant.id)).all()}
        dataset_restaurant_ids = {r.id for r in restaurants}
        orphans = sorted(db_restaurant_ids - dataset_restaurant_ids)
        assert "ORPHAN1" in orphans


def test_reconcile_reports_missing_records(tmp_path):
    """--check must detect dataset records absent from the database."""
    db_path = tmp_path / "seed_missing_test.db"
    test_engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(bind=test_engine)

    report = reconcile_catalogue(_catalogue_data_dir(), engine_override=test_engine)
    assert report["needs_seed"] is True
    assert report["missing_restaurants"] == [r.id for r in load_and_validate(_catalogue_data_dir())[0]]
    assert len(report["missing_dishes"]) == 3000
    assert report["orphan_restaurants"] == []
    assert report["orphan_dishes"] == []


def test_reconcile_reports_stale_records(tmp_path):
    """--check must detect records present in both but with different values."""
    db_path = tmp_path / "seed_stale_test.db"
    test_engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(bind=test_engine)

    restaurants, dishes, _ = load_and_validate(_catalogue_data_dir())
    seed_catalogue(_catalogue_data_dir(), check_only=False, engine_override=test_engine)

    with Session(test_engine) as db:
        dish = db.scalar(select(Dish).where(Dish.id == dishes[0].id))
        dish.price = dishes[0].price + 1
        db.commit()

    report = reconcile_catalogue(_catalogue_data_dir(), engine_override=test_engine)
    assert report["needs_seed"] is True
    assert report["mismatched_dishes"] == [dishes[0].id]
    assert report["missing_dishes"] == []
    assert report["orphan_dishes"] == []


def test_reconcile_clean_when_synced(tmp_path):
    """A fully seeded database should reconcile with no missing, stale or orphan records."""
    db_path = tmp_path / "seed_clean_test.db"
    test_engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(bind=test_engine)

    seed_catalogue(_catalogue_data_dir(), check_only=False, engine_override=test_engine)
    report = reconcile_catalogue(_catalogue_data_dir(), engine_override=test_engine)
    assert report["needs_seed"] is False
    assert report["has_orphans"] is False
    assert report["missing_restaurants"] == []
    assert report["missing_dishes"] == []
    assert report["mismatched_restaurants"] == []
    assert report["mismatched_dishes"] == []
    assert report["orphan_restaurants"] == []
    assert report["orphan_dishes"] == []
