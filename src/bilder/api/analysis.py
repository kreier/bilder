"""FastAPI router for Phase 6 Advanced Analysis, Clustering & Non-Authoritative Proposals."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..analysis import (
    AnalysisError,
    AnalysisNotFoundError,
    AnalysisValidationError,
    bulk_decide_proposals,
    create_person_proposal,
    decide_proposal,
    find_similar_photos,
    get_analysis_summary,
    list_clusters,
    list_proposals,
    run_analysis,
)
from ..catalog import connect_catalog, initialize_catalog
from ..collections import CollectionValidationError
from ..jobs import BackgroundJobManager, JobConflictError
from ..metadata import MetadataValidationError
from ..thumbnails import get_thumbnail_cache_stats


class RunAnalysisRequest(BaseModel):
    max_hamming: int = Field(default=10, ge=0, le=32)
    burst_window_seconds: int = Field(default=10, ge=1, le=300)
    event_window_hours: int = Field(default=3, ge=1, le=72)
    recompute_signatures: bool = False
    warm_thumbnails: bool = False
    year: str | None = None
    path_prefix: str | None = None
    workers: int = Field(default=2, ge=1, le=4)
    sync: bool = False


class DecideProposalRequest(BaseModel):
    action: str
    decided_by: str = "user"
    chosen_value: str | None = None


class BulkDecideProposalsRequest(BaseModel):
    action: str
    proposal_ids: list[int] | None = None
    proposal_type: str | None = None
    max_phash_distance: int | None = Field(default=None, ge=0, le=32)
    decided_by: str = "user"


class CreatePersonProposalRequest(BaseModel):
    photo_id: int
    person_name: str
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    reason: str | None = None
    evidence: dict[str, Any] | None = None


def create_analysis_router(
    *,
    catalog_database_path: Path,
    job_manager: BackgroundJobManager,
    thumbnail_cache_dir: Path | None = None,
) -> APIRouter:
    """Build the Phase 6 Advanced Analysis FastAPI router."""

    resolved_thumb_dir = (
        thumbnail_cache_dir
        if thumbnail_cache_dir is not None
        else catalog_database_path.parent / "thumbnails"
    )
    router = APIRouter(prefix="/api/analysis", tags=["analysis"])

    def _run(fn: Any) -> Any:
        conn = connect_catalog(catalog_database_path)
        try:
            initialize_catalog(conn)
            return fn(conn)
        except AnalysisNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (
            AnalysisValidationError,
            CollectionValidationError,
            MetadataValidationError,
        ) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except AnalysisError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        finally:
            conn.close()

    @router.get("/summary")
    def api_analysis_summary() -> dict[str, Any]:
        summary = _run(get_analysis_summary)
        summary["thumbnail_cache"] = get_thumbnail_cache_stats(resolved_thumb_dir)
        return summary

    @router.get("/job")
    def api_analysis_job_status() -> dict[str, Any]:
        return job_manager.get_analysis_status()

    @router.post("/run")
    def api_run_analysis(
        payload: RunAnalysisRequest | None = None,
    ) -> dict[str, Any]:
        req = payload or RunAnalysisRequest()
        if req.sync:
            result = _run(
                lambda conn: run_analysis(
                    conn,
                    max_hamming=req.max_hamming,
                    burst_window_seconds=req.burst_window_seconds,
                    event_window_hours=req.event_window_hours,
                    recompute_signatures=req.recompute_signatures,
                    warm_thumbnails=req.warm_thumbnails,
                    thumbnail_cache_dir=resolved_thumb_dir,
                    year=req.year,
                    path_prefix=req.path_prefix,
                    workers=req.workers,
                )
            )
            return {"status": "completed", "result": result}
        try:
            return job_manager.start_analysis(
                max_hamming=req.max_hamming,
                burst_window_seconds=req.burst_window_seconds,
                event_window_hours=req.event_window_hours,
                recompute_signatures=req.recompute_signatures,
                warm_thumbnails=req.warm_thumbnails,
                thumbnail_cache_dir=resolved_thumb_dir,
                year=req.year,
                path_prefix=req.path_prefix,
                workers=req.workers,
            )
        except JobConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/job/cancel")
    def api_cancel_analysis() -> dict[str, Any]:
        return job_manager.cancel_analysis()

    @router.get("/proposals")
    def api_list_proposals(
        status: str | None = Query(default=None),
        proposal_type: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: list_proposals(
                conn,
                status=status,
                proposal_type=proposal_type,
                limit=limit,
                offset=offset,
            )
        )

    @router.post("/proposals/person")
    def api_create_person_proposal(
        payload: CreatePersonProposalRequest,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: create_person_proposal(
                conn,
                photo_id=payload.photo_id,
                person_name=payload.person_name,
                confidence=payload.confidence,
                reason=payload.reason,
                evidence=payload.evidence,
            )
        )

    @router.post("/proposals/bulk-decide")
    def api_bulk_decide_proposals(
        payload: BulkDecideProposalsRequest,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: bulk_decide_proposals(
                conn,
                action=payload.action,
                proposal_ids=payload.proposal_ids,
                proposal_type=payload.proposal_type,
                max_phash_distance=payload.max_phash_distance,
                decided_by=payload.decided_by,
            )
        )

    @router.post("/proposals/{proposal_id}/decide")
    def api_decide_proposal(
        proposal_id: int,
        payload: DecideProposalRequest,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: decide_proposal(
                conn,
                proposal_id,
                action=payload.action,
                decided_by=payload.decided_by,
                chosen_value=payload.chosen_value,
            )
        )

    @router.get("/clusters")
    def api_list_clusters(
        cluster_type: str | None = Query(default=None),
        limit: int = Query(default=40, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: list_clusters(
                conn,
                cluster_type=cluster_type,
                limit=limit,
                offset=offset,
            )
        )

    @router.get("/photos/{photo_id}/similar")
    def api_find_similar_photos(
        photo_id: int,
        max_distance: int = Query(default=16, ge=0, le=32),
        limit: int = Query(default=24, ge=1, le=100),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: find_similar_photos(
                conn,
                photo_id,
                max_distance=max_distance,
                limit=limit,
            )
        )

    return router
