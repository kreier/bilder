"""FastAPI router for Phase 4 Preservation workflows (ADR 0003)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from ..catalog import connect_catalog, initialize_catalog
from ..preservation import (
    PreservationApprovalError,
    PreservationError,
    PreservationNotFoundError,
    PreservationValidationError,
    analyze_preservation_recommendations,
    approve_operation,
    bulk_decide_operations,
    execute_operation,
    get_preservation_summary,
    list_operations,
    list_preservation_photos,
    list_quarantine_items,
    recommend_operation,
    reject_operation,
    request_restore_for_quarantine_item,
    set_scan_root_role,
    swap_duplicate_operation,
)


class ScanRootRoleRequest(BaseModel):
    role: str
    quarantine_path: str | None = None


class ApproveOperationRequest(BaseModel):
    approved_by: str = "user"


class RejectOperationRequest(BaseModel):
    note: str | None = None


class ExecuteOperationRequest(BaseModel):
    dry_run: bool = True
    confirm: bool = False


class MarkDeletedRequest(BaseModel):
    photo_id: int
    reason: str = "Explicitly marked deleted by user"


class BulkDecideOperationsRequest(BaseModel):
    operation_ids: list[int]
    action: str
    approved_by: str = "user"
    note: str | None = None


def create_preservation_router(
    *,
    catalog_database_path: Path,
    quarantine_dir: Path | None = None,
    source_root_path: str | None = None,
) -> APIRouter:
    """Build the /api/preservation FastAPI router."""

    router = APIRouter(prefix="/api/preservation", tags=["preservation"])

    def _run(fn: Any) -> Any:
        conn = connect_catalog(catalog_database_path)
        try:
            initialize_catalog(conn)
            return fn(conn)
        except PreservationNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (PreservationApprovalError, PreservationValidationError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except PreservationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        finally:
            conn.close()

    @router.get("/summary")
    def preservation_summary() -> dict[str, Any]:
        payload = _run(
            lambda conn: get_preservation_summary(
                conn, quarantine_dir=quarantine_dir
            )
        )
        payload["source_root_path"] = source_root_path
        return payload

    @router.get("/photos")
    def preservation_photos(
        state: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: list_preservation_photos(
                conn, state=state, limit=limit, offset=offset
            )
        )

    @router.put("/roots/{root_id}/role")
    def update_scan_root_role(
        root_id: int,
        payload: ScanRootRoleRequest,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: set_scan_root_role(
                conn,
                root_id,
                role=payload.role,
                quarantine_path=payload.quarantine_path,
            )
        )

    @router.post("/analyze")
    def analyze_preservation() -> dict[str, Any]:
        return _run(
            lambda conn: analyze_preservation_recommendations(
                conn, quarantine_dir=quarantine_dir
            )
        )

    @router.get("/operations")
    def get_operations(
        status: str | None = Query(default=None),
        operation_type: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _run(
            lambda conn: list_operations(
                conn,
                status=status,
                operation_type=operation_type,
                limit=limit,
                offset=offset,
            )
        )

    @router.post("/operations/mark-deleted")
    def recommend_mark_deleted(payload: MarkDeletedRequest) -> dict[str, Any]:
        def _create(conn: Any) -> dict[str, Any]:
            op_id = recommend_operation(
                conn,
                operation_type="mark_deleted",
                photo_id=payload.photo_id,
                reason=payload.reason,
            )
            return list_operations(conn, limit=1)["operations"][0] if op_id else {}

        return _run(_create)

    @router.post("/operations/bulk-decide")
    def bulk_decide_preservation_ops(
        payload: BulkDecideOperationsRequest,
    ) -> dict[str, Any]:
        return _run(
            lambda conn: bulk_decide_operations(
                conn,
                operation_ids=payload.operation_ids,
                action=payload.action,
                approved_by=payload.approved_by,
                note=payload.note,
            )
        )

    @router.post("/operations/{operation_id}/swap-duplicate")
    def swap_preservation_duplicate(operation_id: int) -> dict[str, Any]:
        return _run(
            lambda conn: swap_duplicate_operation(
                conn, operation_id, quarantine_dir=quarantine_dir
            )
        )

    @router.post("/operations/{operation_id}/approve")
    def approve_preservation_op(
        operation_id: int,
        payload: ApproveOperationRequest | None = None,
    ) -> dict[str, Any]:
        req = payload or ApproveOperationRequest()
        return _run(
            lambda conn: approve_operation(
                conn, operation_id, approved_by=req.approved_by
            )
        )

    @router.post("/operations/{operation_id}/reject")
    def reject_preservation_op(
        operation_id: int,
        payload: RejectOperationRequest | None = None,
    ) -> dict[str, Any]:
        req = payload or RejectOperationRequest()
        return _run(
            lambda conn: reject_operation(conn, operation_id, note=req.note)
        )

    @router.post("/operations/{operation_id}/execute")
    def execute_preservation_op(
        operation_id: int,
        payload: ExecuteOperationRequest | None = None,
    ) -> dict[str, Any]:
        req = payload or ExecuteOperationRequest()
        return _run(
            lambda conn: execute_operation(
                conn,
                operation_id,
                dry_run=req.dry_run,
                confirm=req.confirm,
                quarantine_dir=quarantine_dir,
            )
        )

    @router.get("/quarantine")
    def get_quarantine_items(
        state: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return {
            "items": _run(lambda conn: list_quarantine_items(conn, state=state))
        }

    @router.post("/quarantine/{item_id}/request-restore")
    def request_quarantine_restore(item_id: int) -> dict[str, Any]:
        return _run(
            lambda conn: request_restore_for_quarantine_item(conn, item_id)
        )

    return router
