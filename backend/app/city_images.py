"""City and dish ID lookup for source-mapped food photographs."""
import json
from pathlib import Path

IMAGE_MAP_PATH = Path(__file__).resolve().parents[1] / "data" / "city_dish_images.json"
CITY_DISH_IMAGES: dict[str, dict[str, str]] = json.loads(IMAGE_MAP_PATH.read_text(encoding="utf-8"))


def image_path(city: str | None, dish_id: str | None) -> str | None:
    if not city or not dish_id:
        return None
    return CITY_DISH_IMAGES.get(city.lower(), {}).get(str(dish_id))
