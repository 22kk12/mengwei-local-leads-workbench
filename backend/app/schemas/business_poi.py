from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BusinessPOIFetchRequest(BaseModel):
    account_id: int | None = None
    city: str = Field(min_length=2, max_length=32)
    area_keyword: str = Field(min_length=2, max_length=64)
    ring_id: str | None = Field(default=None, max_length=32)
    scan_rounds: int = Field(default=9, ge=1, le=25)


class BusinessPOIFetchResponse(BaseModel):
    account_id: int | None = None
    city: str
    area_keyword: str
    zone_tag: str
    ring_id: str | None = None
    center: str
    center_name: str
    center_location: str
    count: int
    raw_count: int = 0
    stored_count: int = 0
    source_batch: int = 1
    batch_label: str = ""
    completed_batches: int = 0
    recommended_total_batches: int = 0
    remaining_batches: int = 0
    total_grid_centers: int = 0
    completed_grid_centers: int = 0
    coverage_rate: float = 0.0
    zone_asset_count: int = 0
    zone_deployable_count: int = 0
    coverage_status: str = "scanning"
    spacing_removed_count: int = 0
    min_spacing_meters: int = 1000
    fetch_rounds: int = 1
    scan_mode: str = "center_expansion"
    district_grid_count: int = 0
    cleaned_count: int = 0
    duplicate_removed_count: int = 0
    prefix_dedupe_count: int = 0
    fine_grained_removed_count: int = 0
    final_parent_count: int = 0
    cluster_count: int = 0
    completed_cluster_count: int = 0
    asset_count: int = 0
    cooldown_count: int = 0
    quality_score: int = 0
    clusters: list[dict[str, Any]] = Field(default_factory=list)
    poi_list: list[dict[str, Any]]
    all_poi_list: list[dict[str, Any]]
    core_zone: list[dict[str, Any]]
    wealth_zone: list[dict[str, Any]]
    city_zone: list[dict[str, Any]]


class BusinessPOIScanJobCreateResponse(BaseModel):
    job_id: int
    status: str
    message: str


class BusinessPOIScanJobStatusResponse(BaseModel):
    job_id: int
    status: str
    progress_percent: int = 0
    message: str = ""
    error_message: str | None = None
    result: BusinessPOIFetchResponse | None = None


class POIAssetZoneOption(BaseModel):
    city: str
    zone_tag: str
    count: int
    deployable_count: int = 0
    completed_batches: int = 0
    latest_source_batch: int = 0
    total_grid_centers: int = 0
    completed_grid_centers: int = 0
    coverage_rate: float = 0.0
    cluster_count: int = 0
    cooldown_count: int = 0
    quality_score: int = 0


class POIAssetItem(BaseModel):
    id: int
    city: str
    zone_tag: str
    poi_id: str
    name: str
    address: str | None = None
    location: str | None = None
    deployable: bool = True
    source_batch: int = 1
    batch_label: str | None = None
    cluster_id: int | None = None
    cluster_name: str | None = None
    usage_count: int = 0


class POIAssetListResponse(BaseModel):
    zone_options: list[POIAssetZoneOption]
    selected_city: str | None = None
    selected_zone_tag: str | None = None
    count: int
    raw_count: int = 0
    stored_count: int = 0
    spacing_removed_count: int = 0
    min_spacing_meters: int = 1000
    fetch_rounds: int = 1
    deployable_count: int = 0
    min_spacing_meters: int = 1000
    completed_batches: int = 0
    latest_source_batch: int = 0
    total_grid_centers: int = 0
    completed_grid_centers: int = 0
    coverage_rate: float = 0.0
    cluster_count: int = 0
    completed_cluster_count: int = 0
    asset_count: int = 0
    cooldown_count: int = 0
    quality_score: int = 0
    clusters: list[dict[str, Any]] = Field(default_factory=list)
    poi_list: list[POIAssetItem]


class POIAssetDeleteResponse(BaseModel):
    deleted_count: int
    city: str | None = None
    zone_tag: str | None = None


class CityDeployPlanRequest(BaseModel):
    city: str = Field(min_length=2, max_length=32)
    anchor_keyword: str | None = Field(default=None, max_length=64)


class CityDeployRing(BaseModel):
    id: str
    label: str
    radius_km: float
    radius_meters: int
    recommended_distance: str
    scene: str
    douyin_tip: str
    is_default: bool = False


class CityDeployPlanResponse(BaseModel):
    city: str
    anchor_keyword: str | None = None
    center_name: str
    center_location: str
    city_level: str
    strategy: str
    rings: list[CityDeployRing]
