from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import os
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "backend" / "data"
ASSETS = ROOT / "public" / "images" / "foods"
OUTPUT = ROOT / "generated_food_images"
MANIFEST = OUTPUT / "generation_manifest.json"
FAILED = OUTPUT / "failed_dishes.json"
MAPPING_CSV = OUTPUT / "dish_image_mapping.csv"
MAPPING_JSON = OUTPUT / "dish_image_mapping.json"
MODEL_DEFAULT = "gemini-3.1-flash-image"
PRICE_USD_1K = 0.067


def normalize(value: str) -> str:
    value = re.sub(r"\s*\((regular|large|special|combo)\)\s*$", "", value, flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def load_dishes() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
    restaurants = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
    return dishes, {r["id"]: r for r in restaurants}


def existing_base_records(dishes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Match the 46 local base photos to their exact canonical dataset records."""
    image_names = {normalize(p.stem.split("_", 1)[1].replace("_", " ")): p.name
                   for p in ASSETS.glob("[0-9][0-9]_*.jpg")}
    bases: dict[str, dict[str, Any]] = {}
    for dish in dishes:
        key = normalize(dish["name"])
        if key in image_names and key not in bases:
            bases[key] = dish
    if len(image_names) != 46 or len(bases) != 46:
        raise RuntimeError(f"Expected 46 base image mappings; found {len(image_names)} files and {len(bases)} dataset matches")
    return {dish["id"]: {"dish_id": dish["id"], "dish_name": dish["name"],
                          "restaurant_id": dish["restaurant_id"],
                          "image_path": f"public/images/foods/{image_names[key]}",
                          "source": "existing_base"}
            for key, dish in bases.items()}


def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def read_manifest() -> dict[str, Any]:
    if MANIFEST.exists():
        try:
            state = json.loads(MANIFEST.read_text(encoding="utf-8"))
            if isinstance(state, dict) and isinstance(state.get("generated", {}), dict):
                return state
        except (OSError, json.JSONDecodeError):
            pass
    return {"model": None, "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": None, "dataset_count": 0, "existing_count": 0,
            "target_generated_count": 0, "generated": {}, "failed": [],
            "similarity_flags": []}


def save_mapping(existing: dict[str, dict[str, Any]], generated: dict[str, Any]) -> None:
    rows = list(existing.values()) + [v["mapping"] for v in generated.values()]
    rows.sort(key=lambda x: x["dish_id"])
    atomic_json(MAPPING_JSON, rows)
    with MAPPING_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["dish_id", "dish_name", "restaurant_id", "image_path", "source"])
        writer.writeheader()
        writer.writerows(rows)


def image_hashes(existing: dict[str, dict[str, Any]], generated: dict[str, Any]) -> list[tuple[str, str, str]]:
    hashes: list[tuple[str, str, str]] = []
    for dish_id, row in existing.items():
        path = ROOT / row["image_path"]
        if path.exists():
            hashes.append((dish_id, hashlib.sha256(path.read_bytes()).hexdigest(), dhash(path)))
    for dish_id, row in generated.items():
        path = ROOT / row["mapping"]["image_path"]
        if path.exists():
            hashes.append((dish_id, hashlib.sha256(path.read_bytes()).hexdigest(), dhash(path)))
    return hashes


def dhash(path: Path) -> str:
    """Small dependency-free perceptual hash used to flag near-duplicates for review."""
    with Image.open(path) as image:
        pixels = list(image.convert("L").resize((9, 8)).getdata())
    bits = [pixels[y * 9 + x] > pixels[y * 9 + x + 1] for y in range(8) for x in range(8)]
    return "".join("1" if bit else "0" for bit in bits)


def hamming(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b))


def make_prompt(dish: dict[str, Any], restaurant: dict[str, Any]) -> str:
    return (f"Create one independent, photorealistic square 1:1 restaurant food photograph of {dish['name']}. "
            f"Dish style: {restaurant.get('cuisine', 'Indian')} cuisine. Show a single appetizing serving, "
            "accurate recognizable Indian food ingredients and natural textures, realistic garnish, attractive "
            "ceramic serving plate, soft natural restaurant-window light, professional food photography, "
            "subtle uncluttered background, close three-quarter camera angle. Keep this dish visually distinct. "
            "No text, letters, logo, watermark, border, collage, split panel, duplicate serving, or people.")


def generate_image(client: Any, model: str, prompt: str) -> bytes:
    response = client.interactions.create(
        model=model,
        input=prompt,
        response_format={"type": "image", "mime_type": "image/jpeg", "aspect_ratio": "1:1", "image_size": "1K"},
    )
    image = getattr(getattr(response, "output_image", None), "data", None)
    if not image:
        raise RuntimeError("Gemini response did not contain an output image")
    raw = base64.b64decode(image, validate=True)
    with Image.open(io.BytesIO(raw)) as opened:
        opened.load()
        if opened.width < 256 or opened.height < 256 or opened.width != opened.height:
            raise RuntimeError(f"Expected a square image >=256px; received {opened.width}x{opened.height}")
        output = io.BytesIO()
        opened.convert("RGB").save(output, format="JPEG", quality=92, optimize=True)
        return output.getvalue()


def package_batch(batch_no: int, generated: dict[str, Any]) -> None:
    batch_name = f"batch_{batch_no:04d}"
    batch_dir = OUTPUT / "batches" / batch_name
    members = [v for v in generated.values() if v["batch"] == batch_name]
    if not members:
        return
    zip_path = OUTPUT / "archives" / f"{batch_name}.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    temp = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for item in members:
            image_path = ROOT / item["mapping"]["image_path"]
            archive.write(image_path, image_path.relative_to(OUTPUT).as_posix())
        mapping_rows = [v["mapping"] for v in members]
        archive.writestr("dish_image_mapping.json", json.dumps(mapping_rows, indent=2, ensure_ascii=False))
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=["dish_id", "dish_name", "restaurant_id", "image_path", "source"])
        writer.writeheader(); writer.writerows(mapping_rows)
        archive.writestr("dish_image_mapping.csv", stream.getvalue())
    temp.replace(zip_path)


def run(limit: int | None, batch_size: int, rpm: float, retries: int) -> int:
    load_dotenv(ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("GEMINI_API_KEY is missing from the backend environment; no generation requests were sent.", file=sys.stderr)
        return 2
    dishes, restaurants = load_dishes()
    if len(dishes) != 3000:
        raise RuntimeError(f"Expected 3,000 dataset records; found {len(dishes)}")
    existing = existing_base_records(dishes)
    if len(dishes) - len(existing) != 2954:
        raise RuntimeError("Expected 2,954 dishes without an existing base image")
    state = read_manifest()
    generated: dict[str, Any] = state.setdefault("generated", {})
    model = os.getenv("GEMINI_IMAGE_MODEL", MODEL_DEFAULT).strip() or MODEL_DEFAULT
    state.update(model=model, dataset_count=len(dishes), existing_count=len(existing), target_generated_count=2954)
    # Recover files written just before an interruption even if the manifest
    # update did not finish. This prevents a completed image being regenerated.
    for index, dish in enumerate(dishes):
        if dish["id"] in existing or dish["id"] in generated:
            continue
        batch_name = f"batch_{index // batch_size + 1:04d}"
        recovered = OUTPUT / "batches" / batch_name / f"{dish['id']}.jpg"
        if recovered.exists():
            try:
                with Image.open(recovered) as image:
                    image.verify()
                digest = hashlib.sha256(recovered.read_bytes()).hexdigest()
                perceptual = dhash(recovered)
                generated[dish["id"]] = {"mapping": {"dish_id": dish["id"], "dish_name": dish["name"],
                    "restaurant_id": dish["restaurant_id"], "image_path": recovered.relative_to(ROOT).as_posix(),
                    "source": "gemini_generated"}, "sha256": digest, "dhash": perceptual,
                    "batch": batch_name, "generated_at": "recovered_from_file"}
            except Exception:
                recovered.unlink(missing_ok=True)
    pending = [d for d in dishes if d["id"] not in existing and d["id"] not in generated]
    selected = pending[:limit] if limit is not None else pending
    usd_per_image = float(os.getenv("GEMINI_IMAGE_1K_USD", str(PRICE_USD_1K)))
    print(f"Dataset: {len(dishes)}; existing mapped images: {len(existing)}; to generate: {len(selected)} this run / {2954} total")
    print(f"Model: {model}; 1K estimate: ${usd_per_image:.3f}/image; preview estimate: ${len(selected)*usd_per_image:.2f}; full-run estimate: ${2954*usd_per_image:,.2f} USD, plus input tokens/tax and any retries.")
    print(f"Rate limit: {rpm:g} requests/minute; batch size: {batch_size}; output: {OUTPUT}")
    if generated:
        state["generated"] = generated
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_json(MANIFEST, state)
        save_mapping(existing, generated)
    if not selected:
        print("No ungenerated dishes remain for this run.")
        return 0

    from google import genai  # official Google GenAI SDK
    client = genai.Client(api_key=api_key)
    hashes = image_hashes(existing, generated)
    failed: list[dict[str, str]] = state.get("failed", [])
    failed_ids = {item.get("dish_id") for item in failed}
    delay = 60.0 / max(0.1, rpm)
    last_request = 0.0
    fatal_auth = False
    try:
        for dish in selected:
            dataset_index = dishes.index(dish)
            batch_no = dataset_index // batch_size + 1
            batch_name = f"batch_{batch_no:04d}"
            batch_dir = OUTPUT / "batches" / batch_name
            batch_dir.mkdir(parents=True, exist_ok=True)
            target = batch_dir / f"{dish['id']}.jpg"
            error_message = ""
            for attempt in range(retries + 1):
                wait = delay - (time.monotonic() - last_request)
                if wait > 0: time.sleep(wait)
                last_request = time.monotonic()
                try:
                    raw = generate_image(client, model, make_prompt(dish, restaurants[dish["restaurant_id"]]))
                    temp = target.with_suffix(".jpg.tmp")
                    temp.write_bytes(raw)
                    digest = hashlib.sha256(raw).hexdigest()
                    perceptual = dhash(temp)
                    duplicate = next((item for item in hashes if item[1] == digest), None)
                    if duplicate:
                        temp.unlink(missing_ok=True)
                        raise RuntimeError(f"Exact duplicate image returned for {duplicate[0]}; duplicate rejected")
                    near = next((item for item in hashes if hamming(item[2], perceptual) <= 5), None)
                    temp.replace(target)
                    image_path = target.relative_to(ROOT).as_posix()
                    mapping = {"dish_id": dish["id"], "dish_name": dish["name"],
                               "restaurant_id": dish["restaurant_id"], "image_path": image_path,
                               "source": "gemini_generated"}
                    entry = {"mapping": mapping, "sha256": digest, "dhash": perceptual,
                             "batch": batch_name, "generated_at": datetime.now(timezone.utc).isoformat()}
                    generated[dish["id"]] = entry
                    hashes.append((dish["id"], digest, perceptual))
                    if near:
                        state.setdefault("similarity_flags", []).append({"dish_id": dish["id"], "similar_to_dish_id": near[0], "dhash_distance": hamming(near[2], perceptual), "review": True})
                    if dish["id"] in failed_ids:
                        failed = [row for row in failed if row.get("dish_id") != dish["id"]]
                        failed_ids.discard(dish["id"])
                    state["failed"] = failed
                    state["updated_at"] = datetime.now(timezone.utc).isoformat()
                    atomic_json(MANIFEST, state)
                    atomic_json(FAILED, failed)
                    save_mapping(existing, generated)
                    package_batch(batch_no, generated)
                    print(f"Saved {dish['id']} — {dish['name']}" + (f" (similarity flagged against {near[0]})" if near else ""))
                    error_message = ""
                    break
                except Exception as exc:  # retry only this dish; never skip silently
                    error_message = f"{type(exc).__name__}: {exc}"
                    fatal_auth = getattr(exc, "status_code", None) in (401, 403) or type(exc).__name__ == "AuthenticationError"
                    if attempt < retries and not fatal_auth:
                        time.sleep(min(60.0, 2 ** attempt))
            if error_message:
                failed = [row for row in failed if row.get("dish_id") != dish["id"]]
                failed.append({"dish_id": dish["id"], "dish_name": dish["name"], "error": error_message})
                state["failed"] = failed
                state["updated_at"] = datetime.now(timezone.utc).isoformat()
                atomic_json(MANIFEST, state); atomic_json(FAILED, failed); save_mapping(existing, generated)
                print(f"Failed {dish['id']}: {error_message}", file=sys.stderr)
                if fatal_auth:
                    print("Stopping generation: Gemini authentication failed. Correct GEMINI_API_KEY and resume.", file=sys.stderr)
                    break
    finally:
        client.close()
    print(f"Run complete: {len(generated)} generated; {len(failed)} currently failed; {len(state.get('similarity_flags', []))} visual similarity flags.")
    return 0 if not any(row["dish_id"] in {d["id"] for d in selected} for row in failed) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Resumable Gemini dish image generator")
    parser.add_argument("--preview", type=int, metavar="N", help="Generate only the first N pending dishes")
    parser.add_argument("--limit", type=int, help="Generate at most N pending dishes")
    parser.add_argument("--confirm-full-run", action="store_true", help="Explicitly authorize a full generation run after preview review")
    parser.add_argument("--batch-size", type=int, default=int(os.getenv("IMAGE_GENERATION_BATCH_SIZE", "25")))
    parser.add_argument("--requests-per-minute", type=float, default=float(os.getenv("IMAGE_GENERATION_RPM", "10")))
    parser.add_argument("--retries", type=int, default=int(os.getenv("IMAGE_GENERATION_RETRIES", "4")))
    args = parser.parse_args()
    if args.batch_size < 1 or args.requests_per_minute <= 0 or args.retries < 0:
        parser.error("batch-size and requests-per-minute must be positive; retries cannot be negative")
    limit = args.preview if args.preview is not None else args.limit
    if limit is not None and limit < 1:
        parser.error("preview/limit must be positive")
    if args.preview is None and (limit is None or limit >= 2954) and not args.confirm_full_run:
        parser.error("Full generation requires --confirm-full-run after you review the preview and cost estimate")
    return run(limit, args.batch_size, args.requests_per_minute, args.retries)


if __name__ == "__main__":
    raise SystemExit(main())
