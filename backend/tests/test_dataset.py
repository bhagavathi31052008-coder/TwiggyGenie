from pathlib import Path

from app.domain.dataset import load_and_validate


def test_official_catalogue_validates_without_modification():
    data_dir = Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"
    restaurants, dishes, intents = load_and_validate(data_dir)
    assert len(restaurants) == 120
    assert len(dishes) == 3000
    assert len(intents) == 40
    assert restaurants[0].id == "R001"
    assert dishes[0].id == "D0001"
