"""Validate and install the supplied city-specific dish image archives."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path, PurePosixPath

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ARCHIVES = {
    "bengaluru": ("Bengaluru", "bangaloredisheswith name.zip"),
    "hyderabad": ("Hyderabad", "hyderabaddisheswith id.zip"),
    "chennai": ("Chennai", "chennai_dishes_with_ids_and_names.zip"),
    "mumbai": ("Mumbai", "mumbaidishes_with_dish_ids_and_names.zip"),
    "delhi": ("Delhi", "delhifood_with_dish_ids_and_names.zip"),
    "pune": ("Pune", "punedishes_with_dish_ids_and_names.zip"),
}
IMAGE_EXTENSIONS = {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}


def _column(headers: list[str], *names: str) -> str | None:
    normalize = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    by_normalized = {normalize(header): header for header in headers}
    return next((by_normalized[normalize(name)] for name in names if normalize(name) in by_normalized), None)


def _canonical_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _read_missing_from_readme(readme: str) -> list[dict[str, str]]:
    missing: list[dict[str, str]] = []
    in_missing_section = False
    for line in readme.splitlines():
        if re.search(r"\bmissing(?:\s+menu)?\s+image\b", line, re.IGNORECASE):
            in_missing_section = True
            continue
        if in_missing_section:
            match = re.search(r"\b(D\d{4})\s*[–—-]\s*(.+)", line)
            if match:
                missing.append({"dish_id": match.group(1), "note": match.group(2).strip(" -*")})
            elif line.strip() and not line.lstrip().startswith("-"):
                in_missing_section = False
    return missing


def integrate(archives_dir: Path, extract: bool = True) -> dict:
    dataset_restaurants = json.loads((ROOT / "backend" / "data" / "restaurants.json").read_text(encoding="utf-8"))
    dataset_dishes = json.loads((ROOT / "backend" / "data" / "dishes.json").read_text(encoding="utf-8"))
    restaurant_by_id = {str(row["id"]): row for row in dataset_restaurants}
    dish_by_id = {str(row["id"]): row for row in dataset_dishes}
    image_root = ROOT / "public" / "images" / "dishes"
    map_path = ROOT / "src" / "data" / "cityDishImageMap.ts"
    backend_map_path = ROOT / "backend" / "data" / "city_dish_images.json"

    report: dict = {
        "official_dataset": {"restaurants": len(dataset_restaurants), "dishes": len(dataset_dishes)},
        "cities": {},
        "cross_city_duplicate_hashes": [],
        "totals": {},
    }
    image_hashes: dict[str, list[dict[str, str]]] = defaultdict(list)
    type_map: dict[str, str] = {}
    total_csv_rows = total_extracted = total_mapped = 0

    for city_slug, (official_city, archive_name) in ARCHIVES.items():
        archive_path = archives_dir / archive_name
        city_report = {
            "official_city": official_city,
            "source_archive": archive_name,
            "archive_image_entries": 0,
            "images_extracted": 0,
            "mapped_dish_ids": [],
            "missing_dish_ids": [],
            "unmatched_csv_entries": [],
            "unmatched_archive_images": [],
            "duplicate_file_hashes": [],
            "invalid_images": [],
            "archive_crc_error": None,
        }
        report["cities"][city_slug] = city_report
        if not archive_path.is_file():
            raise FileNotFoundError(f"Required source archive not found: {archive_path}")

        with zipfile.ZipFile(archive_path) as archive:
            city_report["archive_crc_error"] = archive.testzip()
            if city_report["archive_crc_error"]:
                raise ValueError(f"{archive_name} has a corrupt ZIP member: {city_report['archive_crc_error']}")
            members = [item for item in archive.infolist() if not item.is_dir()]
            member_by_name = {item.filename: item for item in members}
            image_members = [
                item for item in members
                if PurePosixPath(item.filename).suffix.lower() in IMAGE_EXTENSIONS
            ]
            city_report["archive_image_entries"] = len(image_members)
            csv_members = [item for item in members if item.filename.lower().endswith(".csv")]
            readme_members = [item for item in members if PurePosixPath(item.filename).name.lower().startswith("readme")]
            if len(csv_members) != 1:
                raise ValueError(f"{archive_name} must contain exactly one mapping CSV; found {len(csv_members)}")

            rows = list(csv.DictReader(io.StringIO(archive.read(csv_members[0]).decode("utf-8-sig"))))
            total_csv_rows += len(rows)
            headers = list(rows[0]) if rows else []
            id_column = _column(headers, "dish_id", "Dish ID")
            name_column = _column(headers, "dish_name", "Dish name")
            filename_column = _column(
                headers, "image_filename", "Renamed image filename", "renamed_image_file", "filename"
            )
            checksum_column = _column(headers, "sha256", "SHA-256")
            if not id_column or not name_column or not filename_column:
                raise ValueError(f"{archive_name} has an unsupported mapping CSV schema: {headers}")

            basenames: dict[str, list[str]] = defaultdict(list)
            for item in image_members:
                basenames[PurePosixPath(item.filename).name].append(item.filename)

            mapped_sources: dict[str, str] = {}
            seen_ids: set[str] = set()
            for row_number, row in enumerate(rows, start=2):
                dish_id = (row.get(id_column) or "").strip()
                dish_name = (row.get(name_column) or "").strip()
                filename = (row.get(filename_column) or "").strip()
                if not filename or filename.upper().startswith("MISSING"):
                    if dish_id:
                        city_report["missing_dish_ids"].append({
                            "dish_id": dish_id,
                            "dish_name": dish_name,
                            "source": "mapping_csv",
                        })
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": dish_id or None,
                        "dish_name": dish_name or None, "image_filename": filename or None,
                        "reason": "image_not_supplied",
                    })
                    continue
                if PurePosixPath(filename).name != filename or "\\" in filename or ".." in filename:
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": dish_id or None,
                        "dish_name": dish_name or None, "image_filename": filename,
                        "reason": "unsafe_or_non_basename_filename",
                    })
                    continue
                matches = basenames.get(filename, [])
                if len(matches) != 1:
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": dish_id or None,
                        "dish_name": dish_name or None, "image_filename": filename,
                        "reason": "image_missing_or_ambiguous",
                    })
                    continue
                member_name = matches[0]
                member = member_by_name[member_name]
                data = archive.read(member)
                digest = hashlib.sha256(data).hexdigest()
                if checksum_column:
                    expected_hash = (row.get(checksum_column) or "").strip().lower()
                    if expected_hash and expected_hash != digest:
                        city_report["unmatched_csv_entries"].append({
                            "row": row_number, "dish_id": dish_id or None,
                            "dish_name": dish_name or None, "image_filename": filename,
                            "reason": "csv_sha256_mismatch",
                        })
                        continue
                if not dish_id:
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": None, "dish_name": dish_name or None,
                        "image_filename": filename, "reason": "csv_row_has_no_dish_id",
                    })
                    continue
                dish = dish_by_id.get(dish_id)
                restaurant = restaurant_by_id.get(str(dish.get("restaurant_id"))) if dish else None
                if not dish or not restaurant:
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": dish_id, "dish_name": dish_name,
                        "image_filename": filename, "reason": "dish_id_not_in_official_dataset",
                    })
                    continue
                if restaurant["city"].lower() != official_city.lower():
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": dish_id, "dish_name": dish_name,
                        "image_filename": filename, "reason": "dish_belongs_to_another_city",
                    })
                    continue
                if _canonical_name(dish["name"]) != _canonical_name(dish_name):
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": dish_id, "dish_name": dish_name,
                        "official_dish_name": dish["name"], "image_filename": filename,
                        "reason": "dish_name_does_not_match_official_record",
                    })
                    continue
                if dish_id in seen_ids:
                    city_report["unmatched_csv_entries"].append({
                        "row": row_number, "dish_id": dish_id, "dish_name": dish_name,
                        "image_filename": filename, "reason": "duplicate_dish_id_in_mapping",
                    })
                    continue
                seen_ids.add(dish_id)
                path = f"/images/dishes/{city_slug}/{filename}"
                type_map[f"{city_slug}:{dish_id}"] = path
                mapped_sources[member_name] = dish_id
                city_report["mapped_dish_ids"].append({
                    "dish_id": dish_id,
                    "csv_dish_name": dish_name,
                    "official_dish_name": dish["name"],
                    "image_filename": filename,
                    "image_path": path,
                    "sha256": digest,
                    "image_size_bytes": len(data),
                    "name_exactly_equal": dish["name"] == dish_name,
                })
                image_hashes[digest].append({"city": city_slug, "dish_id": dish_id, "filename": filename})

            readme = archive.read(readme_members[0]).decode("utf-8", errors="replace") if readme_members else ""
            for missing in _read_missing_from_readme(readme):
                if not any(item["dish_id"] == missing["dish_id"] for item in city_report["missing_dish_ids"]):
                    city_report["missing_dish_ids"].append({**missing, "source": "archive_readme"})

            if extract:
                mapped_member_names = set(mapped_sources)
                extracted_names: set[str] = set()
                for member in image_members:
                    basename = PurePosixPath(member.filename).name
                    if basename in extracted_names:
                        city_report["unmatched_archive_images"].append({
                            "filename": member.filename, "reason": "duplicate_basename",
                        })
                        continue
                    extracted_names.add(basename)
                    data = archive.read(member)
                    try:
                        with Image.open(io.BytesIO(data)) as image:
                            image.verify()
                    except Exception as error:
                        city_report["invalid_images"].append({"filename": basename, "error": str(error)})
                        continue
                    destination = image_root / city_slug / basename
                    if basename not in mapped_member_names:
                        destination = image_root / city_slug / "unmapped" / basename
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.exists():
                        if hashlib.sha256(destination.read_bytes()).digest() != hashlib.sha256(data).digest():
                            raise ValueError(f"Refusing to overwrite a different image: {destination}")
                    else:
                        destination.write_bytes(data)
                    city_report["images_extracted"] += 1
                    total_extracted += 1
                    digest = hashlib.sha256(data).hexdigest()
                    if basename not in mapped_member_names:
                        image_hashes[digest].append({"city": city_slug, "dish_id": "", "filename": basename})
                    if basename not in mapped_member_names:
                        city_report["unmatched_archive_images"].append({
                            "filename": basename, "reason": "not_mapped_to_an_official_dish",
                        })

        mapped_rows = city_report["mapped_dish_ids"]
        total_mapped += len(mapped_rows)
        city_report["mapped_count"] = len(mapped_rows)
        city_report["missing_dish_ids"].sort(key=lambda item: item["dish_id"])
        if city_report["invalid_images"]:
            raise ValueError(f"Invalid source image(s) found in {archive_name}; see report before serving them.")

    for city_slug, city_report in report["cities"].items():
        city_report["duplicate_file_hashes"] = [
            {"sha256": digest, "records": records}
            for digest, records in image_hashes.items()
            if len(records) > 1 and any(record["city"] == city_slug for record in records)
        ]
    report["cross_city_duplicate_hashes"] = [
        {"sha256": digest, "records": records}
        for digest, records in image_hashes.items()
        if len({record["city"] for record in records}) > 1
    ]
    report["totals"] = {
        "csv_rows": total_csv_rows,
        "images_extracted": total_extracted,
        "mapped_dish_ids": total_mapped,
        "missing_dish_ids": sum(len(city["missing_dish_ids"]) for city in report["cities"].values()),
        "unmatched_csv_entries": sum(len(city["unmatched_csv_entries"]) for city in report["cities"].values()),
        "unmatched_archive_images": sum(len(city["unmatched_archive_images"]) for city in report["cities"].values()),
        "invalid_images": sum(len(city["invalid_images"]) for city in report["cities"].values()),
    }

    if extract:
        entries = "\n".join(
            f"  {json.dumps(key)}: {json.dumps(value)},"
            for key, value in sorted(type_map.items())
        )
        backend_map: dict[str, dict[str, str]] = {city_slug: {} for city_slug in ARCHIVES}
        for key, path in type_map.items():
            city_slug, dish_id = key.split(":", 1)
            backend_map[city_slug][dish_id] = path
        map_path.write_text(
            "/* Generated by backend/scripts/integrate_city_dish_images.py. */\n"
            f"export const CITY_DISH_IMAGE_MAP: Record<string, string> = {{\n{entries}\n}};\n",
            encoding="utf-8",
        )
        backend_map_path.write_text(json.dumps(backend_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report_path = ROOT / "docs" / "city_dish_image_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives-dir", type=Path, default=Path.home() / "Downloads")
    args = parser.parse_args()
    report = integrate(args.archives_dir)
    print(json.dumps(report["totals"], ensure_ascii=False))
    for city, values in report["cities"].items():
        print(
            f"{city}: extracted={values['images_extracted']}, mapped={values['mapped_count']}, "
            f"missing={','.join(item['dish_id'] for item in values['missing_dish_ids']) or 'none'}, "
            f"unmatched={len(values['unmatched_csv_entries']) + len(values['unmatched_archive_images'])}, "
            f"invalid={len(values['invalid_images'])}"
        )


if __name__ == "__main__":
    main()
