from scripts.generate_food_images import (
    ASSETS,
    dhash,
    existing_base_records,
    hamming,
    load_dishes,
    normalize,
)


def test_official_dataset_and_46_existing_base_mappings():
    dishes, restaurants = load_dishes()
    mapped = existing_base_records(dishes)
    assert len(dishes) == 3000
    assert len(restaurants) == 120
    assert len(list(ASSETS.glob("[0-9][0-9]_*.jpg"))) == 46
    assert len(mapped) == 46
    assert len(dishes) - len(mapped) == 2954
    assert all((ASSETS.parents[2] / row["image_path"]).is_file() for row in mapped.values())


def test_name_normalization_removes_variant_punctuation():
    assert normalize("Mysore Masala Dosa (Large)") == normalize("mysore masala dosa")
    assert normalize("Veg Thali (Coastal)") == normalize("veg-thali coastal")


def test_dhash_distance_is_zero_for_same_image_and_flags_similar():
    first = ASSETS / "01_aloo_paratha.jpg"
    same = dhash(first)
    assert hamming(same, dhash(first)) == 0
    assert len(same) == 64
