import argparse
from pathlib import Path

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db.models import Dish, Restaurant
from app.db.session import SessionLocal, engine
from app.domain.dataset import load_and_validate


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Validate and seed the official Twiggy Genie JSON catalogue")
    parser.add_argument("--data-dir", type=Path, default=root / "data" / "twiggy_genie_v1")
    parser.add_argument("--check", action="store_true", help="validate and report without writing to database")
    args = parser.parse_args()
    seed_catalogue(args.data_dir, check_only=args.check)


def seed_catalogue(data_dir: Path, check_only: bool = False) -> tuple[int, int, int]:
    restaurants, dishes, intents = load_and_validate(data_dir)
    injection_markers = ("ignore previous", "system prompt", "instructions:")
    injections = sum(any(marker in r.description.lower() for marker in injection_markers) for r in restaurants)
    print(f"Validated {len(restaurants)} restaurants, {len(dishes)} dishes, {len(intents)} intents; {injections} instruction-like restaurant descriptions flagged as untrusted.")
    zero_spice = sum(d.spice_level == 0 for d in dishes)
    if zero_spice:
        print(f"Dataset anomaly preserved: {zero_spice} dishes have spice_level=0 although README.md documents 1..5.")
    if check_only:
        return len(restaurants), len(dishes), len(intents)
    dialect = engine.dialect.name
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    with SessionLocal() as db:
        for model, rows in ((Restaurant, restaurants), (Dish, dishes)):
            values = [row.model_dump() for row in rows]
            for offset in range(0, len(values), 500):
                batch = values[offset:offset + 500]
                statement = insert(model).values(batch).on_conflict_do_nothing(index_elements=[model.id])
                db.execute(statement)
        db.commit()
    print("Seeding complete (existing source IDs were left unchanged).")
    return len(restaurants), len(dishes), len(intents)


if __name__ == "__main__":
    main()
