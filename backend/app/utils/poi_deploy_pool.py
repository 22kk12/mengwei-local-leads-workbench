from __future__ import annotations

from typing import Any

from app.utils.poi_filter import distance_meters


DEFAULT_MIN_POI_SPACING_METERS = 1000


def filter_deployable_pois(
    poi_records: list[dict[str, Any]],
    *,
    min_spacing_meters: int = DEFAULT_MIN_POI_SPACING_METERS,
) -> list[dict[str, Any]]:
    """Keep only POIs that are far enough apart for repeated local publishing."""

    selected: list[dict[str, Any]] = []
    for record in poi_records:
        location = str(record.get("location") or "").strip()
        if not location:
            continue
        if _is_far_enough_from_selected(location, selected, min_spacing_meters):
            selected.append(record)
    return selected


def mark_deployable_pois(
    poi_records: list[dict[str, Any]],
    *,
    min_spacing_meters: int = DEFAULT_MIN_POI_SPACING_METERS,
) -> tuple[list[dict[str, Any]], int]:
    """Return copied records with a deployable flag and the deployable count."""

    deployable_records = filter_deployable_pois(poi_records, min_spacing_meters=min_spacing_meters)
    deployable_keys = {_record_key(item) for item in deployable_records}
    marked: list[dict[str, Any]] = []
    for record in poi_records:
        copied = dict(record)
        copied["deployable"] = _record_key(record) in deployable_keys
        marked.append(copied)
    return marked, len(deployable_records)


def _is_far_enough_from_selected(
    location: str,
    selected_records: list[dict[str, Any]],
    min_spacing_meters: int,
) -> bool:
    for selected in selected_records:
        distance = distance_meters(location, str(selected.get("location") or ""))
        if distance is None or distance < min_spacing_meters:
            return False
    return True


def _record_key(record: dict[str, Any]) -> str:
    return "|".join(
        [
            str(record.get("asset_id") or record.get("id") or record.get("poi_id") or ""),
            str(record.get("name") or ""),
            str(record.get("location") or ""),
        ]
    )
