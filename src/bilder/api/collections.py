"""FastAPI router for Phase 5 Search, Timeline, Collections, Tags, People & Previews."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from ..catalog import connect_catalog, initialize_catalog
from ..collections import (
    CollectionError,
    CollectionNotFoundError,
    CollectionValidationError,
    PreviewUnsupportedError,
    add_photo_person,
    add_photo_tag,
    add_photos_to_collection,
    bulk_add_person,
    bulk_add_tag,
    create_collection,
    delete_collection,
    get_map_clusters,
    get_map_photos,
    get_overview_highlights,
    get_search_facets,
    get_timeline_buckets,
    list_collections,
    list_people,
    remove_photo_from_collection,
    remove_photo_person,
    remove_photo_tag,
    resolve_photo_preview_target,
    search_photos,
    update_collection,
)
from ..raw_preview import extract_embedded_jpeg
from ..thumbnails import THUMBNAIL_PRESETS, get_or_create_thumbnail


class CreateCollectionRequest(BaseModel):
    name: str
    description: str | None = None


class UpdateCollectionRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class AddCollectionPhotosRequest(BaseModel):
    photo_ids: list[int]


class NameRequest(BaseModel):
    name: str


class BulkNameRequest(BaseModel):
    photo_ids: list[int]
    name: str


def create_collections_router(
    *,
    catalog_database_path: Path,
    thumbnail_cache_dir: Path | None = None,
) -> APIRouter:
    """Build the Stage 5 FastAPI router."""

    resolved_thumb_dir = (
        thumbnail_cache_dir
        if thumbnail_cache_dir is not None
        else catalog_database_path.parent / "thumbnails"
    )
    router = APIRouter(prefix="/api", tags=["search-collections"])

    def _run(fn: Any) -> Any:
        conn = connect_catalog(catalog_database_path)
        try:
            initialize_catalog(conn)
            return fn(conn)
        except CollectionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PreviewUnsupportedError as exc:
            raise HTTPException(status_code=415, detail=str(exc)) from exc
        except CollectionValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except CollectionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        finally:
            conn.close()

    @router.get("/search")
    def api_search(
        q: str | None = Query(default=None),
        date_from: str | None = Query(default=None),
        date_to: str | None = Query(default=None),
        year: str | None = Query(default=None),
        month: str | None = Query(default=None),
        undated: bool = Query(default=False),
        camera: str | None = Query(default=None),
        format: str | None = Query(default=None),
        scan_root_id: int | None = Query(default=None),
        collection_id: int | None = Query(default=None),
        tag: str | None = Query(default=None),
        person: str | None = Query(default=None),
        state: str | None = Query(default=None),
        has_gps: bool | None = Query(default=None),
        min_rating: int | None = Query(default=None, ge=1, le=5),
        sort: str = Query(default="date_desc"),
        limit: int = Query(default=60, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: search_photos(
                conn,
                q=q,
                date_from=date_from,
                date_to=date_to,
                year=year,
                month=month,
                undated=undated,
                camera=camera,
                fmt=format,
                scan_root_id=scan_root_id,
                collection_id=collection_id,
                tag=tag,
                person=person,
                state=state,
                has_gps=has_gps,
                min_rating=min_rating,
                sort=sort,
                limit=limit,
                offset=offset,
            )
        )

    @router.get("/search/facets")
    def api_search_facets() -> dict[str, Any]:
        return _run(get_search_facets)

    @router.get("/overview/highlights")
    def api_overview_highlights(
        month_day: str | None = Query(default=None),
        limit: int = Query(default=12, ge=1, le=24),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: get_overview_highlights(
                conn,
                catalog_database_path=catalog_database_path,
                month_day=month_day,
                limit=limit,
            )
        )

    @router.get("/timeline")
    def api_timeline() -> dict[str, Any]:
        return _run(get_timeline_buckets)

    @router.get("/map/clusters")
    def api_map_clusters(
        zoom: str = Query(default="world"),
    ) -> dict[str, Any]:
        return _run(lambda conn: get_map_clusters(conn, zoom=zoom))

    @router.get("/map/photos")
    def api_map_photos(
        lat_min: float = Query(...),
        lat_max: float = Query(...),
        lon_min: float = Query(...),
        lon_max: float = Query(...),
        limit: int = Query(default=48, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: get_map_photos(
                conn,
                lat_min=lat_min,
                lat_max=lat_max,
                lon_min=lon_min,
                lon_max=lon_max,
                limit=limit,
                offset=offset,
            )
        )

    @router.get("/collections")
    def api_list_collections() -> dict[str, Any]:
        return {"collections": _run(list_collections)}

    @router.post("/collections")
    def api_create_collection(payload: CreateCollectionRequest) -> dict[str, Any]:
        return _run(
            lambda conn: create_collection(
                conn, name=payload.name, description=payload.description
            )
        )

    @router.put("/collections/{collection_id}")
    def api_update_collection(
        collection_id: int,
        payload: UpdateCollectionRequest,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: update_collection(
                conn,
                collection_id,
                name=payload.name,
                description=payload.description,
            )
        )

    @router.delete("/collections/{collection_id}")
    def api_delete_collection(collection_id: int) -> dict[str, Any]:
        _run(lambda conn: delete_collection(conn, collection_id))
        return {"deleted": True, "collection_id": collection_id}

    @router.post("/collections/{collection_id}/photos")
    def api_add_collection_photos(
        collection_id: int,
        payload: AddCollectionPhotosRequest,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: add_photos_to_collection(
                conn, collection_id, payload.photo_ids
            )
        )

    @router.delete("/collections/{collection_id}/photos/{photo_id}")
    def api_remove_collection_photo(
        collection_id: int,
        photo_id: int,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: remove_photo_from_collection(
                conn, collection_id, photo_id
            )
        )

    @router.post("/photos/bulk/tags")
    def api_bulk_add_tag(payload: BulkNameRequest) -> dict[str, Any]:
        return _run(lambda conn: bulk_add_tag(conn, payload.photo_ids, payload.name))

    @router.post("/photos/bulk/people")
    def api_bulk_add_person(payload: BulkNameRequest) -> dict[str, Any]:
        return _run(
            lambda conn: bulk_add_person(conn, payload.photo_ids, payload.name)
        )

    @router.post("/photos/{photo_id}/tags")
    def api_add_photo_tag(photo_id: int, payload: NameRequest) -> dict[str, Any]:
        return _run(lambda conn: add_photo_tag(conn, photo_id, payload.name))

    @router.delete("/photos/{photo_id}/tags/{tag_name}")
    def api_remove_photo_tag(photo_id: int, tag_name: str) -> dict[str, Any]:
        return _run(lambda conn: remove_photo_tag(conn, photo_id, tag_name))

    @router.get("/people")
    def api_list_people() -> dict[str, Any]:
        return {"people": _run(list_people)}

    @router.post("/photos/{photo_id}/people")
    def api_add_photo_person(photo_id: int, payload: NameRequest) -> dict[str, Any]:
        return _run(lambda conn: add_photo_person(conn, photo_id, payload.name))

    @router.delete("/photos/{photo_id}/people/{person_name}")
    def api_remove_photo_person(photo_id: int, person_name: str) -> dict[str, Any]:
        return _run(lambda conn: remove_photo_person(conn, photo_id, person_name))

    @router.get("/photos/{photo_id}/preview")
    def api_photo_preview(
        photo_id: int,
        size: str = Query(default="full"),
    ) -> Response:
        if size not in {"full", *THUMBNAIL_PRESETS.keys()}:
            raise HTTPException(
                status_code=400,
                detail="Invalid size parameter. Use 'thumb', 'medium', or 'full'.",
            )
        file_path, media_type, file_version_id = _run(
            lambda conn: resolve_photo_preview_target(conn, photo_id)
        )
        if size in THUMBNAIL_PRESETS and file_version_id is not None:
            cached = get_or_create_thumbnail(
                file_path,
                cache_dir=resolved_thumb_dir,
                file_version_id=file_version_id,
                size=size,
            )
            if cached is not None:
                thumb_path, thumb_media = cached
                return FileResponse(
                    thumb_path,
                    media_type=thumb_media,
                    headers={"Cache-Control": "private, max-age=86400"},
                )

        if media_type == "image/heif" and size != "full":
            # Fallback to cached medium thumbnail if thumb creation failed
            cached_med = (
                get_or_create_thumbnail(
                    file_path,
                    cache_dir=resolved_thumb_dir,
                    file_version_id=file_version_id,
                    size="medium",
                )
                if file_version_id is not None
                else None
            )
            if cached_med is not None:
                return FileResponse(
                    cached_med[0],
                    media_type=cached_med[1],
                    headers={"Cache-Control": "private, max-age=86400"},
                )

        if media_type == "image/x-raw-embedded":
            jpeg_bytes = extract_embedded_jpeg(file_path)
            if not jpeg_bytes:
                raise HTTPException(
                    status_code=415,
                    detail=f"Photo #{photo_id} RAW file has no extractable embedded JPEG preview.",
                )
            return Response(
                content=jpeg_bytes,
                media_type="image/jpeg",
                headers={"Cache-Control": "private, max-age=3600"},
            )

        return FileResponse(
            file_path,
            media_type=media_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )

    return router
