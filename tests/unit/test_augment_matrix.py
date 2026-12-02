"""D6 scenario matrix + seeded augment smoke."""

from __future__ import annotations

from PIL import Image

from app.testing.augment import apply_recipe, expected_status_for_recipe, load_matrix


def test_matrix_loads_scenarios() -> None:
    matrix = load_matrix()
    scenarios = matrix.get("scenarios") or []
    assert len(scenarios) >= 5
    ids = {s["id"] for s in scenarios}
    assert "phone_skew" in ids
    assert "glare_hotspot" in ids


def test_augment_is_seeded_deterministic() -> None:
    img = Image.new("RGB", (200, 120), color=(240, 240, 240))
    recipe = {
        "skew_degrees": 4.0,
        "blur_radius": 0.5,
        "glare": 0.2,
        "jpeg_quality": 70,
        "noise": 0.1,
    }
    a = apply_recipe(img, recipe, seed=7)
    b = apply_recipe(img, recipe, seed=7)
    assert a.size == b.size
    assert list(a.getdata()) == list(b.getdata())
    assert expected_status_for_recipe({"expect_status": "needs_review"}) == "needs_review"
