import argparse
from pathlib import Path

from sqlalchemy import select, text as sa_text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import sessionmaker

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


def _rows_by_id(model, db):
    return {row.id: row for row in db.scalars(select(model)).all()}


def _columns(model):
    return [c.name for c in model.__table__.columns if c.name != "id"]


def _same_value(expected, actual) -> bool:
    if isinstance(expected, list):
        return sorted(expected) == sorted(actual or [])
    return expected == actual


def _same_row(model, dataset_row, db_row, columns) -> bool:
    return all(_same_value(getattr(dataset_row, col), getattr(db_row, col)) for col in columns)


def reconcile_catalogue(data_dir, engine_override=None) -> dict:
    """Read-only reconciliation between the JSON dataset and the database.

    Reports records that are in the dataset but missing from the database
    (needs a seed insert), records present in both but with different values
    (needs a seed update), and records in the database that are not in the
    dataset (orphans). No writes are performed.
    """
    restaurants, dishes, intents = load_and_validate(data_dir)
    effective_engine = engine_override or engine
    with sessionmaker(bind=effective_engine, autoflush=False, expire_on_commit=False)() as db:
        db_restaurants = _rows_by_id(Restaurant, db)
        db_dishes = _rows_by_id(Dish, db)
        ds_restaurants = {r.id: r for r in restaurants}
        ds_dishes = {d.id: d for d in dishes}
        report = {
            "dataset": {"restaurants": len(restaurants), "dishes": len(dishes), "intents": len(intents)},
            "database": {"restaurants": len(db_restaurants), "dishes": len(db_dishes)},
            "missing_restaurants": sorted(set(ds_restaurants) - set(db_restaurants)),
            "missing_dishes": sorted(set(ds_dishes) - set(db_dishes)),
            "orphan_restaurants": sorted(set(db_restaurants) - set(ds_restaurants)),
            "orphan_dishes": sorted(set(db_dishes) - set(ds_dishes)),
            "mismatched_restaurants": [rid for rid in sorted(set(ds_restaurants) & set(db_restaurants))
                                       if not _same_row(Restaurant, ds_restaurants[rid], db_restaurants[rid],
                                                       _columns(Restaurant))],
            "mismatched_dishes": [did for did in sorted(set(ds_dishes) & set(db_dishes))
                                  if not _same_row(Dish, ds_dishes[did], db_dishes[did], _columns(Dish))],
        }
        report["needs_seed"] = bool(report["missing_restaurants"] or report["missing_dishes"]
                                    or report["mismatched_restaurants"] or report["mismatched_dishes"])
        report["has_orphans"] = bool(report["orphan_restaurants"] or report["orphan_dishes"])
        return report


def _print_reconciliation(report: dict) -> None:
    print(f"Dataset: {report['dataset']['restaurants']} restaurants, "
          f"{report['dataset']['dishes']} dishes, {report['dataset']['intents']} intents.")
    print(f"Database: {report['database']['restaurants']} restaurants, "
          f"{report['database']['dishes']} dishes.")
    if report["missing_restaurants"]:
        print(f"Missing from DB (dataset-only, would be inserted): "
              f"{report['missing_restaurants'][:20]}")
    if report["missing_dishes"]:
        print(f"Missing from DB (dataset-only, would be inserted): "
              f"{report['missing_dishes'][:20]}")
    if report["mismatched_restaurants"]:
        print(f"Present but stale (would be updated): "
              f"{report['mismatched_restaurants'][:20]}")
    if report["mismatched_dishes"]:
        print(f"Present but stale (would be updated): "
              f"{report['mismatched_dishes'][:20]}")
    if report["orphan_restaurants"]:
        print(f"Orphaned restaurants in DB (not in dataset): "
              f"{report['orphan_restaurants'][:20]}")
    if report["orphan_dishes"]:
        print(f"Orphaned dishes in DB (not in dataset): {report['orphan_dishes'][:20]}")
    if not (report["missing_restaurants"] or report["missing_dishes"]
            or report["mismatched_restaurants"] or report["mismatched_dishes"]
            or report["orphan_restaurants"] or report["orphan_dishes"]):
        print("Catalogue fully reconciled.")
    else:
        print("Seed fixes missing/stale records idempotently; orphans require an explicit "
              "prune decision and are not deleted automatically.")


def seed_catalogue(data_dir: Path, check_only: bool = False, engine_override=None) -> tuple[int, int, int]:
    restaurants, dishes, intents = load_and_validate(data_dir)
    injection_markers = ("ignore previous", "system prompt", "instructions:")
    injections = sum(any(marker in r.description.lower() for marker in injection_markers) for r in restaurants)
    print(f"Validated {len(restaurants)} restaurants, {len(dishes)} dishes, {len(intents)} intents; {injections} instruction-like restaurant descriptions flagged as untrusted.")
    zero_spice = sum(d.spice_level == 0 for d in dishes)
    if zero_spice:
        print(f"Dataset anomaly preserved: {zero_spice} dishes have spice_level=0 although README.md documents 1..5.")
    if check_only:
        report = reconcile_catalogue(data_dir, engine_override=engine_override)
        _print_reconciliation(report)
        return len(restaurants), len(dishes), len(intents)
    effective_engine = engine_override or engine
    dialect = effective_engine.dialect.name
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    session_factory = sessionmaker(bind=effective_engine, autoflush=False, expire_on_commit=False)
    with session_factory() as db:
        for model, rows in ((Restaurant, restaurants), (Dish, dishes)):
            values = [row.model_dump() for row in rows]
            for offset in range(0, len(values), 500):
                batch = values[offset:offset + 500]
                update_cols = {c.name for c in model.__table__.columns if c.name != "id"}
                stmt = insert(model).values(batch)
                statement = stmt.on_conflict_do_update(
                    index_elements=[model.id],
                    set_={col: sa_text(f"excluded.{col}") for col in update_cols},
                )
                db.execute(statement)
        db.commit()
    print("Seeding complete (existing records updated to match dataset).")
    return len(restaurants), len(dishes), len(intents)


if __name__ == "__main__":
    main()
