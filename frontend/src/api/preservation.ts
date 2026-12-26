import { apiRequest, FORCE_WASM } from "./client";

export type PreservationState =
    | "preserved"
    | "new"
    | "missing"
    | "deleted"
    | "quarantined"
    | "restorable";

export interface ScanRootRoleItem {
    scan_root_id: number;
    path: string;
    label: string | null;
    is_active: boolean;
    role: "canonical" | "external";
    quarantine_path: string | null;
    role_updated_at: string | null;
    present_files: number;
    missing_files: number;
}

export interface PreviouslyDeletedMatch {
    photo_id: number;
    file_id: number;
    rel_path: string;
    sha256: string;
    deleted_photo_id: number;
    reason: string | null;
    deleted_at: string;
}

export interface PreservationSummary {
    counts: {
        total_photos: number;
        preserved: number;
        new: number;
        missing: number;
        deleted: number;
        quarantined: number;
        restorable: number;
        previously_deleted_matches: number;
    };
    operations: {
        recommended: number;
        approved: number;
        verified: number;
        rejected: number;
        failed: number;
    };
    scan_roots: ScanRootRoleItem[];
    quarantine: {
        configured: boolean;
        path: string | null;
        writable: boolean;
    };
    source_root_path?: string | null;
    previously_deleted_reappearances: PreviouslyDeletedMatch[];
}

export interface PreservationPhotoItem {
    photo_id: number;
    photo_status: string;
    preservation_state: PreservationState;
    is_restorable: boolean;
    previously_deleted_match: boolean;
    canonical_present_count: number;
    canonical_missing_count: number;
    external_present_count: number;
    quarantined_count: number;
    primary_rel_path: string | null;
    files: Array<{
        id: number;
        scan_root_id: number;
        scan_root_label: string | null;
        root_role: "canonical" | "external";
        rel_path: string;
        state: string;
        sha256: string | null;
        size_bytes: number | null;
    }>;
}

export interface PreservationOperation {
    id: number;
    operation_type: "preserve_to_nas" | "quarantine_file" | "restore_file" | "mark_deleted";
    status: string;
    photo_id: number;
    file_id: number | null;
    source_path: string | null;
    target_path: string | null;
    sha256_before: string | null;
    sha256_after: string | null;
    reason: string;
    dry_run: boolean;
    approved_by: string | null;
    approved_at: string | null;
    executed_at: string | null;
    verified_at: string | null;
    details: Record<string, unknown> | null;
    created_at: string;
    updated_at: string;
}

export interface QuarantineItem {
    id: number;
    photo_id: number;
    file_id: number;
    operation_id: number;
    original_root_id: number;
    original_root_path: string;
    original_root_label: string | null;
    original_rel_path: string;
    quarantine_path: string;
    sha256: string;
    size_bytes: number;
    state: "quarantined" | "restored" | "purged";
    quarantined_at: string;
    restored_at: string | null;
    purged_at: string | null;
    notes: string | null;
}

export interface ExecuteOperationResponse {
    dry_run: boolean;
    verified: boolean;
    plan?: Record<string, unknown>;
    operation: PreservationOperation;
}

function guardWasm(): void {
    if (FORCE_WASM) {
        throw new Error(
            "Preservation workflows require the self-hosted Bilder backend (not available in static GitHub Pages WASM mode).",
        );
    }
}

export async function getPreservationSummary(): Promise<PreservationSummary> {
    guardWasm();
    return apiRequest<PreservationSummary>("/api/preservation/summary");
}

export async function getPreservationPhotos(
    state?: string,
): Promise<{ total: number; photos: PreservationPhotoItem[] }> {
    guardWasm();
    const qs = state ? `?state=${encodeURIComponent(state)}` : "";
    return apiRequest<{ total: number; photos: PreservationPhotoItem[] }>(
        `/api/preservation/photos${qs}`,
    );
}

export async function setScanRootRole(
    rootId: number,
    role: "canonical" | "external",
    quarantinePath?: string,
): Promise<ScanRootRoleItem> {
    guardWasm();
    return apiRequest<ScanRootRoleItem>(`/api/preservation/roots/${rootId}/role`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            role,
            quarantine_path: quarantinePath ?? null,
        }),
    });
}

export async function analyzePreservation(): Promise<{
    created_count: number;
    created_operation_ids: number[];
    by_type: Record<string, number>;
    previously_deleted_reappearances: number;
    photos_evaluated?: number;
    elapsed_ms?: number;
}> {
    guardWasm();
    return apiRequest("/api/preservation/analyze", { method: "POST" });
}

export async function getPreservationOperations(
    status?: string,
    options?: { limit?: number; offset?: number },
): Promise<{ total: number; limit: number; offset: number; operations: PreservationOperation[] }> {
    guardWasm();
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (options?.limit !== undefined) params.set("limit", String(options.limit));
    if (options?.offset !== undefined) params.set("offset", String(options.offset));
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiRequest<{ total: number; limit: number; offset: number; operations: PreservationOperation[] }>(
        `/api/preservation/operations${qs}`,
    );
}

export async function bulkDecidePreservationOperations(
    operationIds: number[],
    action: "approve" | "reject",
): Promise<{ action: string; updated_count: number; skipped_count: number }> {
    guardWasm();
    return apiRequest("/api/preservation/operations/bulk-decide", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            operation_ids: operationIds,
            action,
            approved_by: "user",
        }),
    });
}

export async function approvePreservationOperation(
    opId: number,
): Promise<PreservationOperation> {
    guardWasm();
    return apiRequest<PreservationOperation>(
        `/api/preservation/operations/${opId}/approve`,
        {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ approved_by: "user" }),
        },
    );
}

export async function swapDuplicateOperation(
    opId: number,
): Promise<PreservationOperation> {
    guardWasm();
    return apiRequest<PreservationOperation>(
        `/api/preservation/operations/${opId}/swap-duplicate`,
        { method: "POST" },
    );
}

export async function rejectPreservationOperation(
    opId: number,
    note?: string,
): Promise<PreservationOperation> {
    guardWasm();
    return apiRequest<PreservationOperation>(
        `/api/preservation/operations/${opId}/reject`,
        {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ note: note ?? null }),
        },
    );
}

export async function executePreservationOperation(
    opId: number,
    options: { dry_run: boolean; confirm: boolean },
): Promise<ExecuteOperationResponse> {
    guardWasm();
    return apiRequest<ExecuteOperationResponse>(
        `/api/preservation/operations/${opId}/execute`,
        {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(options),
        },
    );
}

export async function recommendMarkDeleted(
    photoId: number,
    reason?: string,
): Promise<PreservationOperation> {
    guardWasm();
    return apiRequest<PreservationOperation>(
        "/api/preservation/operations/mark-deleted",
        {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                photo_id: photoId,
                reason: reason ?? "Explicitly marked deleted by user",
            }),
        },
    );
}

export async function getQuarantineItems(): Promise<{ items: QuarantineItem[] }> {
    guardWasm();
    return apiRequest<{ items: QuarantineItem[] }>("/api/preservation/quarantine");
}

export async function requestQuarantineRestore(
    itemId: number,
): Promise<PreservationOperation> {
    guardWasm();
    return apiRequest<PreservationOperation>(
        `/api/preservation/quarantine/${itemId}/request-restore`,
        { method: "POST" },
    );
}
