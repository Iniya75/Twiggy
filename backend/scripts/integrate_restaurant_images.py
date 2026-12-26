"""Validate and install supplied restaurant image archives against the official dataset."""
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
from unicodedata import normalize as unicode_normalize

from PIL import Image, UnidentifiedImageError

ROOT = Path(__file__).resolve().parents[2]
ARCHIVES = {
    "bengaluru": ("Bengaluru", ("bengaluru_restaurants_named.zip",)),
    "mumbai": (
        "Mumbai",
        ("mumbai_restaurants_named.zip", "Mumbai_Missing_Restaurant_Images_ID_Name.zip"),
    ),
    "delhi": ("Delhi", ("Delhi_Restaurant_Images_Matched.zip",)),
    "hyderabad": ("Hyderabad", ("Hyderabad_Restaurant_Images_Matched.zip",)),
    "pune": ("Pune", ("Pune_Twiggy_Genie_20_Restaurant_Images.zip",)),
    "chennai": ("Chennai", ("chennai_restaurants_part1.zip", "chennai_restaurants_part2.zip")),
}
IMAGE_SUFFIXES = {".avif", ".jpeg", ".jpg", ".png", ".webp"}
FORMAT_SUFFIXES = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}


def _column(headers: list[str], *names: str) -> str | None:
    normalize = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    by_normalized = {normalize(header): header for header in headers}
    return next((by_normalized[normalize(name)] for name in names if normalize(name) in by_normalized), None)


def _canonical_name(value: str) -> str:
    ascii_name = unicode_normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_name.lower()).strip()


def _safe_filename(name: str) -> str:
    ascii_name = unicode_normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "_", ascii_name).strip("_")


def _image_info(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as image:
        image_format = image.format
        width, height = image.size
        image.verify()
    if image_format not in FORMAT_SUFFIXES:
        raise ValueError(f"unsupported image format: {image_format}")
    return {"format": image_format, "width": width, "height": height}


def _mapping_rows(archive: zipfile.ZipFile, image_members: list[zipfile.ZipInfo], city: str) -> tuple[list[dict], str]:
    csv_members = [member for member in archive.infolist() if not member.is_dir() and member.filename.lower().endswith(".csv")]
    if len(csv_members) > 1:
        raise ValueError(f"{archive.filename} contains multiple mapping CSV files")
    if csv_members:
        csv_member = csv_members[0]
        text = archive.read(csv_member).decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        headers = list(reader.fieldnames or [])
        id_column = _column(headers, "restaurant_id", "restaurant id", "id")
        name_column = _column(headers, "restaurant_name", "restaurant name", "name")
        file_column = _column(headers, "image_filename", "mapped_image_filename", "image_file", "filename", "image")
        city_column = _column(headers, "city")
        cuisine_column = _column(headers, "dataset_cuisine", "cuisine")
        notes_column = _column(headers, "mapping_note", "mapping_notes", "mapping note", "mapping notes")
        image_type_column = _column(headers, "image_type")
        if not id_column or not name_column or not file_column:
            raise ValueError(f"{csv_member.filename} has unsupported columns: {headers}")
        rows = []
        for line, row in enumerate(reader, start=2):
            rows.append({
                "row": line,
                "restaurant_id": (row.get(id_column) or "").strip().upper(),
                "restaurant_name": (row.get(name_column) or "").strip(),
                "city": (row.get(city_column) or city).strip() if city_column else city,
                "dataset_cuisine": (row.get(cuisine_column) or "").strip() if cuisine_column else "",
                "image_filename": (row.get(file_column) or "").strip(),
                "mapping_note": (row.get(notes_column) or "").strip() if notes_column else "",
                "image_type": (row.get(image_type_column) or "").strip() if image_type_column else "",
            })
        return rows, csv_member.filename

    rows = []
    for member in image_members:
        match = re.fullmatch(r"(R\d+)_([^/\\]+)", PurePosixPath(member.filename).stem, re.IGNORECASE)
        if not match:
            continue
        rows.append({
            "row": None,
            "restaurant_id": match.group(1).upper(),
            "restaurant_name": match.group(2).replace("_", " "),
            "city": city,
            "dataset_cuisine": "",
            "image_filename": PurePosixPath(member.filename).name,
            "mapping_note": "",
            "image_type": "",
        })
    return rows, "image filenames (no mapping CSV)"


def integrate(archives_dir: Path) -> dict:
    restaurants = json.loads((ROOT / "backend" / "data" / "restaurants.json").read_text(encoding="utf-8"))
    restaurant_by_id = {str(row["id"]): row for row in restaurants}
    output_root = ROOT / "public" / "images" / "restaurants"
    frontend_map_path = ROOT / "src" / "data" / "restaurantCityImageMap.ts"
    backend_map_path = ROOT / "backend" / "data" / "restaurant_city_images.json"
    report_path = ROOT / "docs" / "restaurant_image_report.json"

    report: dict = {
        "official_dataset": {
            "restaurant_count": len(restaurants),
            "cities": sorted({row["city"] for row in restaurants}),
        },
        "source_archive_count": sum(len(archives) for _, archives in ARCHIVES.values()),
        "cities": {},
        "duplicate_sha256_groups": [],
        "unmapped_official_restaurants": [],
        "totals": {},
    }
    image_hashes: dict[str, list[dict]] = defaultdict(list)
    mapped: dict[str, str] = {}
    pending_files: list[dict] = []
    archive_image_count = mapping_row_count = 0

    for city_slug, (official_city, archive_names) in ARCHIVES.items():
        city_report = {
            "official_city": official_city,
            "archives": [],
            "verified_mappings": [],
            "rejected_mappings": [],
            "unmatched_archive_images": [],
        }
        report["cities"][city_slug] = city_report
        for archive_name in archive_names:
            archive_path = archives_dir / archive_name
            if not archive_path.is_file():
                raise FileNotFoundError(f"Required source archive not found: {archive_path}")
            archive_report = {
                "source_archive": archive_name,
                "mapping_source": None,
                "archive_crc_error": None,
                "image_entries": 0,
                "mapping_rows": 0,
                "verified": 0,
                "rejected": 0,
                "invalid_images": [],
                "source_notes": [],
            }
            city_report["archives"].append(archive_report)
            with zipfile.ZipFile(archive_path) as archive:
                crc_error = archive.testzip()
                archive_report["archive_crc_error"] = crc_error
                if crc_error:
                    raise ValueError(f"{archive_name} has a corrupt ZIP member: {crc_error}")
                image_members = [
                    member for member in archive.infolist()
                    if not member.is_dir() and PurePosixPath(member.filename).suffix.lower() in IMAGE_SUFFIXES
                ]
                archive_report["image_entries"] = len(image_members)
                archive_image_count += len(image_members)
                readme_members = [
                    member for member in archive.infolist()
                    if not member.is_dir() and PurePosixPath(member.filename).name.lower().startswith("readme")
                ]
                archive_report["source_notes"] = [
                    {
                        "member": member.filename,
                        "text": archive.read(member).decode("utf-8-sig", errors="replace"),
                    }
                    for member in readme_members
                ]
                member_by_basename: dict[str, list[zipfile.ZipInfo]] = defaultdict(list)
                image_metadata: dict[str, dict] = {}
                for member in image_members:
                    basename = PurePosixPath(member.filename).name
                    member_by_basename[basename].append(member)
                    data = archive.read(member)
                    digest = hashlib.sha256(data).hexdigest()
                    hash_record = {
                        "city": official_city,
                        "archive": archive_name,
                        "member": member.filename,
                        "restaurant_id": None,
                        "verified_mapping": False,
                    }
                    image_hashes[digest].append(hash_record)
                    try:
                        metadata = _image_info(data)
                    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
                        archive_report["invalid_images"].append({
                            "member": member.filename,
                            "sha256": digest,
                            "reason": str(error),
                        })
                        continue
                    image_metadata[member.filename] = {**metadata, "sha256": digest, "size_bytes": len(data)}

                rows, mapping_source = _mapping_rows(archive, image_members, official_city)
                archive_report["mapping_source"] = mapping_source
                archive_report["mapping_rows"] = len(rows)
                mapping_row_count += len(rows)
                referenced_members: set[str] = set()
                seen_archive_ids: set[str] = set()
                for row in rows:
                    reason = None
                    rid = row["restaurant_id"]
                    dataset_record = restaurant_by_id.get(rid)
                    filename = row["image_filename"]
                    candidates = member_by_basename.get(PurePosixPath(filename).name, []) if filename else []
                    if not filename or len(candidates) != 1:
                        reason = "image_missing_or_ambiguous"
                    else:
                        member = candidates[0]
                        referenced_members.add(member.filename)
                    if not reason and not rid:
                        reason = "missing_restaurant_id"
                    if not reason and not dataset_record:
                        reason = "restaurant_id_not_in_official_dataset"
                    if not reason and row["city"].lower() != official_city.lower():
                        reason = "mapping_city_does_not_match_archive_city"
                    if not reason and dataset_record["city"].lower() != official_city.lower():
                        reason = "restaurant_id_belongs_to_another_official_city"
                    if not reason and _canonical_name(dataset_record["name"]) != _canonical_name(row["restaurant_name"]):
                        reason = "restaurant_name_does_not_match_official_record"
                    if not reason and row["dataset_cuisine"] and _canonical_name(dataset_record["cuisine"]) != _canonical_name(row["dataset_cuisine"]):
                        reason = "dataset_cuisine_does_not_match_official_record"
                    if not reason and re.search(r"\bbest[- ]effort only\b|does not match dataset cuisine exactly", row["mapping_note"], re.IGNORECASE):
                        reason = "source_mapping_flagged_best_effort_mismatch"
                    if not reason and member.filename not in image_metadata:
                        reason = "invalid_or_unsupported_image"
                    if not reason and rid in seen_archive_ids:
                        reason = "duplicate_restaurant_id_in_archive"

                    if reason:
                        city_report["rejected_mappings"].append({
                            "archive": archive_name,
                            "row": row["row"],
                            "restaurant_id": rid or None,
                            "provided_name": row["restaurant_name"] or None,
                            "provided_city": row["city"] or None,
                            "provided_cuisine": row["dataset_cuisine"] or None,
                            "official_name": dataset_record["name"] if dataset_record else None,
                            "official_city": dataset_record["city"] if dataset_record else None,
                            "official_cuisine": dataset_record["cuisine"] if dataset_record else None,
                            "image_filename": filename or None,
                            "mapping_note": row["mapping_note"] or None,
                            "image_type": row["image_type"] or None,
                            "reason": reason,
                        })
                        archive_report["rejected"] += 1
                        continue

                    seen_archive_ids.add(rid)
                    mapped_key = f"{city_slug}:{rid}"
                    if mapped_key in mapped:
                        city_report["rejected_mappings"].append({
                            "archive": archive_name,
                            "restaurant_id": rid,
                            "provided_name": row["restaurant_name"],
                            "provided_city": row["city"],
                            "provided_cuisine": row["dataset_cuisine"] or None,
                            "image_filename": filename,
                            "mapping_note": row["mapping_note"] or None,
                            "image_type": row["image_type"] or None,
                            "reason": "duplicate_verified_city_and_restaurant_mapping",
                        })
                        archive_report["rejected"] += 1
                        continue

                    metadata = image_metadata[member.filename]
                    target_name = f"{rid}_{_safe_filename(dataset_record['name'])}{FORMAT_SUFFIXES[metadata['format']]}"
                    target = output_root / city_slug / target_name
                    mapped[mapped_key] = f"/images/restaurants/{city_slug}/{target_name}"
                    image_hash = metadata["sha256"]
                    image_hash_record = next(
                        record for record in image_hashes[image_hash]
                        if record["archive"] == archive_name and record["member"] == member.filename
                    )
                    image_hash_record["restaurant_id"] = rid
                    image_hash_record["verified_mapping"] = True
                    pending_files.append({
                        "archive_path": archive_path,
                        "member": member.filename,
                        "target": target,
                        "sha256": image_hash,
                    })
                    city_report["verified_mappings"].append({
                        "restaurant_id": rid,
                        "restaurant_name": dataset_record["name"],
                        "city": dataset_record["city"],
                        "cuisine": dataset_record["cuisine"],
                        "archive": archive_name,
                        "source_filename": member.filename,
                        "dataset_cuisine": row["dataset_cuisine"] or None,
                        "mapping_note": row["mapping_note"] or None,
                        "image_type": row["image_type"] or None,
                        "image_path": mapped[mapped_key],
                        "format": metadata["format"],
                        "width": metadata["width"],
                        "height": metadata["height"],
                        "size_bytes": metadata["size_bytes"],
                        "sha256": image_hash,
                    })
                    archive_report["verified"] += 1

                city_report["unmatched_archive_images"].extend(
                    {"archive": archive_name, "member": member.filename}
                    for member in image_members if member.filename not in referenced_members
                )

    for digest, records in image_hashes.items():
        if len(records) > 1:
            verified_records = [record for record in records if record["verified_mapping"]]
            report["duplicate_sha256_groups"].append({
                "sha256": digest,
                "archive_image_count": len(records),
                "verified_mapping_count": len(verified_records),
                "records": records,
            })

    for restaurant in restaurants:
        city_slug = restaurant["city"].lower()
        if f"{city_slug}:{restaurant['id']}" not in mapped:
            report["unmapped_official_restaurants"].append({
                "restaurant_id": restaurant["id"],
                "restaurant_name": restaurant["name"],
                "city": restaurant["city"],
            })

    for item in pending_files:
        target: Path = item["target"]
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != item["sha256"]:
            raise FileExistsError(f"Refusing to overwrite a different image: {target}")
    for item in pending_files:
        target = item["target"]
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(item["archive_path"]) as archive:
                target.write_bytes(archive.read(item["member"]))

    sorted_map = dict(sorted(mapped.items()))
    backend_map = {city_slug: {} for city_slug in ARCHIVES}
    for key, path in sorted_map.items():
        city_slug, restaurant_id = key.split(":", 1)
        backend_map[city_slug][restaurant_id] = path
    type_entries = "\n".join(f"  {json.dumps(key)}: {json.dumps(path)}," for key, path in sorted_map.items())
    frontend_map_path.write_text(
        "/* Generated by backend/scripts/integrate_restaurant_images.py. */\n"
        "export const RESTAURANT_CITY_IMAGE_MAP: Readonly<Record<string, string>> = Object.freeze({\n"
        f"{type_entries}\n"
        "});\n",
        encoding="utf-8",
    )
    backend_map_path.write_text(json.dumps(backend_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report["totals"] = {
        "archive_image_entries": archive_image_count,
        "mapping_rows": mapping_row_count,
        "verified_mappings": len(mapped),
        "rejected_mappings": sum(len(city["rejected_mappings"]) for city in report["cities"].values()),
        "unmapped_official_restaurants": len(report["unmapped_official_restaurants"]),
        "duplicate_sha256_groups": len(report["duplicate_sha256_groups"]),
        "duplicate_groups_with_verified_mappings": sum(
            group["verified_mapping_count"] > 1 for group in report["duplicate_sha256_groups"]
        ),
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives-dir", type=Path, default=Path.home() / "Downloads")
    args = parser.parse_args()
    result = integrate(args.archives_dir)
    print(json.dumps(result["totals"], ensure_ascii=False))
    for slug, city in result["cities"].items():
        print(
            f"{city['official_city']}: verified={len(city['verified_mappings'])}, "
            f"rejected={len(city['rejected_mappings'])}"
        )


if __name__ == "__main__":
    main()
