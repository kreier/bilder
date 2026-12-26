"""FastAPI router for Phase 5 Search, Timeline, Collections, Tags, People & Previews."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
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
    create_collection,
    delete_collection,
    get_search_facets,
    get_timeline_buckets,
    list_collections,
    list_people,
    remove_photo_from_collection,
    remove_photo_person,
    remove_photo_tag,
    resolve_photo_preview_file,
    search_photos,
    update_collection,
)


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


def create_collections_router(*, catalog_database_path: Path) -> APIRouter:
    """Build the Stage 5 FastAPI router."""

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

    @router.get("/timeline")
    def api_timeline() -> dict[str, Any]:
        return _run(get_timeline_buckets)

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
    def api_photo_preview(photo_id: int) -> FileResponse:
        file_path, media_type = _run(
            lambda conn: resolve_photo_preview_file(conn, photo_id)
        )
        return FileResponse(
            file_path,
            media_type=media_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )

    return router
