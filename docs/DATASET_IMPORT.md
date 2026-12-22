# Dataset Import

Files in `data/official/` are copied byte for byte from `twiggy_genie_v1.zip`.

## Commands (from `backend/`)
```
python -m app.scripts.migrate
python -m app.scripts.import_dataset --dry-run      # files only, no database
python -m app.scripts.import_dataset                # JSON (default)
python -m app.scripts.import_dataset --format csv   # restaurants and dishes from CSV; intents from JSON
python -m app.scripts.import_dataset --verify-only
```
Reports are written to `reports/`. Exit codes: 0 ok, 1 failed, 2 conflict.

## Behaviour
- All inserts run in one transaction. A failed check rolls everything back.
- Same content again (JSON or CSV): `skipped_unchanged`, nothing inserted.
- Different content: `conflict`, with added, removed and changed fields. Nothing is written.
- Database rows edited after import: `verification_failed`.

## Observed schema
- restaurants: id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band
- dishes: id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens, price, prep_minutes, rating
- intents: id, profile (diet, allergens, city, sometimes budget), text, expect
- Allergens seen: dairy, gluten, soy, peanut, tree_nut, egg, shellfish

## Findings that affect later phases
- README says `spice_level` is 1 to 5; the data holds 0 to 5. Values are kept as they are.
- Dishes have no description or cuisine field.
- `18:00-02:00` opening hours cross midnight.
- There is no delivery-history data, so ETA confidence cannot be measured against real deliveries.
