import {
    getWasmHealth,
    getWasmOverview,
    getWasmScans,
    getWasmSourceStatus,
    getWasmSystemInfo,
} from "./wasm";

function resolveApiBaseUrl(): string {
    const configured = import.meta.env.VITE_API_BASE_URL;
    if (configured !== undefined && configured !== "") {
        return configured.replace(/\/+$/, "");
    }

    const baseUrl = import.meta.env.BASE_URL || "/";
    if (baseUrl === "/" || baseUrl === "./") {
        return "";
    }

    return baseUrl.replace(/\/+$/, "");
}

export const API_BASE_URL = resolveApiBaseUrl();

// Static GitHub Pages builds opt into in-browser SQLite WASM via VITE_FORCE_WASM=true.
export const FORCE_WASM = import.meta.env.VITE_FORCE_WASM === "true";

// Optional fallback when explicitly requested.
const ALLOW_WASM_FALLBACK = import.meta.env.VITE_WASM_FALLBACK === "true";

export interface LatestScan {
    id: number;
    started_at: string;
    completed_at: string | null;
    status: string;
    scan_root: string;
    scanner_version: string;
    source_name: string;
    scan_root_id?: number;
    summary?: Record<string, unknown> | null;
}

export interface Overview {
    schema?: string;
    database: string;
    counts: {
        photos?: number;
        photos_active?: number;
        photos_missing?: number;
        files?: number;
        files_present?: number;
        files_missing?: number;
        findings?: number;
        scan_roots?: number;
        scan_runs?: number;
        scan_events?: number;
        sources: number;
        scan_sessions: number;
        file_versions: number;
        source_copies: number;
        file_observations: number;
    };
    latest_scan: LatestScan | null;
}

export interface SourceStatus {
    configured: boolean;
    source_type: string;
    name: string;
    target: string;
    username: string | null;
    credentials_configured: boolean;
    read_only_mode: boolean;
    connected: boolean;
    message: string;
    checked_at: string | null;
    latency_ms: number | null;
}

export interface FolderScanSummary {
    scan_session_id: number;
    status: string;
    completed_at: string | null;
    present_files: number;
}

export interface FolderEntry {
    name: string;
    rel_path: string;
    modified_at: string | null;
    last_scan?: FolderScanSummary | null;
}

export interface FolderListing {
    rel_path: string;
    parent_path: string | null;
    folders: FolderEntry[];
    folder_count: number;
    file_count: number;
    hidden_count: number;
    current_scan?: FolderScanSummary | null;
}

export interface FolderResponse {
    source: SourceStatus;
    listing: FolderListing;
}

export interface FolderEstimate {
    name: string;
    rel_path: string;
    folder_count: number;
    file_count: number;
    total_bytes: number;
    estimated_hash_seconds: number;
}

export interface TreeEstimate {
    rel_path: string;
    total_folders: number;
    total_files: number;
    total_bytes: number;
    root_files_count: number;
    root_files_bytes: number;
    skipped_hidden: number;
    error_count: number;
    duration_ms: number;
    estimated_hash_seconds: number;
    assumed_mb_per_sec: number;
    children: FolderEstimate[];
}

export interface EstimateJobStatus {
    status: "idle" | "running" | "completed" | "cancelled" | "failed";
    rel_path: string;
    include_hidden: boolean;
    folders_visited: number;
    files_counted: number;
    total_bytes: number;
    current_folder: string | null;
    started_at: string | null;
    completed_at: string | null;
    error: string | null;
    result: TreeEstimate | null;
}

export interface ScanJobStatus {
    status: "idle" | "running" | "completed" | "cancelled" | "failed";
    rel_path: string;
    source_name: string | null;
    scan_session_id: number | null;
    files_processed: number;
    files_total?: number;
    phase_processed?: number;
    phase_total?: number;
    progress_percent?: number | null;
    items_per_second?: number | null;
    eta_seconds?: number | null;
    bytes_hashed: number;
    current_file: string | null;
    phase?: string | null;
    phase_detail?: string | null;
    started_at: string | null;
    completed_at: string | null;
    error: string | null;
}

export interface ThumbnailCacheStats {
    path: string;
    enabled: boolean;
    format: string;
    file_count: number;
    total_bytes: number;
}

export interface SystemInfo {
    application: string;
    version: string;
    database: string;
    catalog_database?: string | null;
    catalog_database_size_bytes?: number | null;
    thumbnail_cache?: ThumbnailCacheStats | null;
    base_path: string;
    static_ui_enabled: boolean;
    running_in_docker?: boolean;
    update_trigger_enabled?: boolean;
    source: SourceStatus;
}

export interface UpdateTriggerStatus {
    state: "idle" | "requested" | "updating" | "completed" | "failed" | string;
    requested_at: string | null;
    target_version: string | null;
    updated_at: string | null;
    message: string | null;
}

export interface UpdateStatus {
    repo: string;
    current_version: string;
    latest_version: string | null;
    latest_tag: string | null;
    release_name: string | null;
    release_url: string;
    published_at: string | null;
    update_available: boolean;
    checked_at: string | null;
    error: string | null;
    running_in_docker: boolean;
    trigger_enabled: boolean;
    trigger: UpdateTriggerStatus;
    update_command: string;
}

export interface HealthInfo {
    status: string;
    application: string;
    version?: string;
    mode?: string;
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${API_BASE_URL}${path}`, init);

    if (!response.ok) {
        let detail = `${response.status} ${response.statusText}`;
        try {
            const payload = (await response.json()) as { detail?: string };
            if (payload?.detail) {
                detail = payload.detail;
            }
        } catch {
            // Keep HTTP status detail if body is not JSON.
        }
        throw new Error(detail);
    }

    return response.json() as Promise<T>;
}

const request = apiRequest;

export async function getOverview(): Promise<Overview> {
    if (FORCE_WASM) {
        return getWasmOverview();
    }

    try {
        return await request<Overview>("/api/overview");
    } catch (err) {
        if (ALLOW_WASM_FALLBACK) {
            console.warn(
                "FastAPI backend not reachable, falling back to in-browser SQLite WASM:",
                err,
            );
            return getWasmOverview();
        }
        throw err;
    }
}

export async function getHealth(): Promise<HealthInfo> {
    if (FORCE_WASM) {
        return getWasmHealth();
    }

    try {
        return await request<HealthInfo>("/api/health");
    } catch (err) {
        if (ALLOW_WASM_FALLBACK) {
            console.warn(
                "FastAPI backend not reachable, falling back to in-browser SQLite WASM:",
                err,
            );
            return getWasmHealth();
        }
        throw err;
    }
}

export async function getScans(): Promise<{ scans: LatestScan[] }> {
    if (FORCE_WASM) {
        return getWasmScans();
    }

    return request<{ scans: LatestScan[] }>("/api/scans");
}

export async function getSourceStatus(): Promise<SourceStatus> {
    if (FORCE_WASM) {
        return getWasmSourceStatus();
    }

    return request<SourceStatus>("/api/source");
}

export async function connectSource(): Promise<SourceStatus> {
    if (FORCE_WASM) {
        return getWasmSourceStatus();
    }

    return request<SourceStatus>("/api/source/connect", {
        method: "POST",
    });
}

export async function getSourceFolders(
    path = "",
    includeHidden = false,
): Promise<FolderResponse> {
    if (FORCE_WASM) {
        throw new Error(
            "Live source browsing requires the self-hosted Bilder backend (not available in static GitHub Pages WASM mode).",
        );
    }

    const params = new URLSearchParams();
    if (path) {
        params.set("path", path);
    }
    if (includeHidden) {
        params.set("include_hidden", "true");
    }
    const query = params.toString();
    return request<FolderResponse>(
        query ? `/api/source/folders?${query}` : "/api/source/folders",
    );
}

export function getDatabaseBackupUrl(): string {
    return `${API_BASE_URL}/api/system/backup/database`;
}

export function getCurationExportUrl(): string {
    return `${API_BASE_URL}/api/system/export/curation`;
}

export interface CurationImportResult {
    collections_restored: number;
    collection_links_added: number;
    tags_added: number;
    people_added: number;
    overrides_applied: number;
    proposals_updated: number;
    unmatched_refs: number;
}

export async function importCurationSnapshot(
    payload: unknown,
): Promise<CurationImportResult> {
    return request<CurationImportResult>("/api/system/import/curation", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });
}

export interface BackupSnapshotSummary {
    label: string;
    database_size_bytes: number;
    photos_total: number;
    photos_active: number;
    files_present: number;
    files_missing: number;
    total_bytes: number;
    scan_roots: number;
    scan_runs: number;
    latest_scan_at: string | null;
    photos_with_gps: number;
    manual_overrides: number;
    collections: number;
    tags: number;
    people: number;
}

export interface BackupCompareFileSample {
    rel_path: string;
    root_path: string;
    sha256: string;
    size_bytes: number;
}

export interface BackupCompareModifiedSample {
    rel_path: string;
    root_path: string;
    old_sha256: string;
    new_sha256: string;
    old_size_bytes: number;
    new_size_bytes: number;
}

export interface BackupCompareMovedSample {
    old_path: string;
    new_path: string;
    sha256: string;
    size_bytes: number;
    kind: "moved" | "retained_elsewhere" | string;
}

export interface BackupCompareResult {
    read_only: boolean;
    root_path_remapped: boolean;
    backup: BackupSnapshotSummary;
    current: BackupSnapshotSummary;
    delta: {
        photos_active: number;
        files_present: number;
        total_bytes: number;
        database_size_bytes: number;
        photos_with_gps: number;
        collections: number;
        tags: number;
        people: number;
        manual_overrides: number;
    };
    changes: {
        unchanged_count: number;
        unchanged_bytes: number;
        added_count: number;
        added_bytes: number;
        added_samples: BackupCompareFileSample[];
        lost_count: number;
        lost_bytes: number;
        lost_samples: BackupCompareFileSample[];
        moved_count: number;
        retained_elsewhere_count: number;
        moved_samples: BackupCompareMovedSample[];
        modified_sha256_count: number;
        modified_sha256_samples: BackupCompareModifiedSample[];
    };
}

export async function compareCatalogBackup(
    file: File,
): Promise<BackupCompareResult> {
    const buffer = await file.arrayBuffer();
    return request<BackupCompareResult>("/api/system/compare-backup", {
        method: "POST",
        headers: {
            "Content-Type": "application/octet-stream",
            "X-Filename": file.name,
        },
        body: buffer,
    });
}

export async function clearThumbnailCache(): Promise<{
    removed_files: number;
    freed_bytes: number;
    cache: ThumbnailCacheStats;
}> {
    return request("/api/system/thumbnails/clear", { method: "POST" });
}

export interface ArchiveStatistics {
    archive: {
        photos_total: number;
        photos_active: number;
        photos_missing: number;
        photos_quarantined: number;
        files_total: number;
        files_present: number;
        files_missing: number;
        file_versions: number;
        exact_duplicate_files: number;
        multi_file_photos: number;
        total_archive_bytes: number;
        avg_file_bytes: number;
        database_size_bytes: number;
        scan_roots: number;
        scan_runs: number;
        oldest_captured_at: string | null;
        newest_captured_at: string | null;
        year_span_count: number;
    };
    thumbnails: {
        path: string;
        enabled: boolean;
        format: string;
        file_count: number;
        grid_thumb_count: number;
        total_bytes: number;
        coverage_percent: number;
    };
    metadata: {
        observations: number;
        photos_with_gps: number;
        gps_percent: number;
        photos_with_conflicts: number;
        date_sources: {
            camera_or_manual: number;
            filesystem_only: number;
            undated: number;
        };
    };
    curation: {
        collections: number;
        tags: number;
        people: number;
        manual_overrides: number;
    };
    analysis: {
        fingerprinted_photos: number;
        coverage_percent: number;
        clusters_by_type: Record<string, number>;
        proposals_by_status: Record<string, number>;
    };
    cameras: Array<{ name: string; count: number; raw_names?: string[] }>;
    cameras_all?: Array<{ name: string; count: number; raw_names?: string[] }>;
    cameras_total_distinct?: number;
    cameras_total_raw_distinct?: number;
    lenses: Array<{ name: string; count: number; raw_names?: string[] }>;
    lenses_all?: Array<{ name: string; count: number; raw_names?: string[] }>;
    lenses_total_distinct?: number;
    formats: Array<{ format: string; count: number; total_bytes: number }>;
    findings_by_classification: Array<{ classification: string; count: number }>;
    years: Array<{ year: string; count: number }>;
    months_seasonality: Array<{ month: string; count: number }>;
    exposure: {
        focal_length: Array<{ label: string; count: number }>;
        iso: Array<{ label: string; count: number }>;
        aperture: Array<{ label: string; count: number }>;
    };
}

export async function getArchiveStatistics(): Promise<ArchiveStatistics> {
    if (FORCE_WASM) {
        throw new Error(
            "Detailed archive statistics require the self-hosted Bilder backend.",
        );
    }
    return request<ArchiveStatistics>("/api/statistics");
}

export function getDiagnosticsExportJsonUrl(): string {
    return `${API_BASE_URL}/api/system/diagnostics-export?format=json`;
}

export interface DiagnosticsTableRow {
    table: string;
    rows: number;
    table_kb: number;
    index_kb: number;
    total_kb: number;
    share_percent: number;
}

export interface DiagnosticsExportReport {
    schema: string;
    privacy_notice: string;
    generated_at: string;
    runtime: {
        bilder_version: string;
        python_version: string;
        platform_system: string;
        platform_machine: string;
        cpu_count: number | null;
        pillow_available: boolean;
        heif_supported: boolean;
    };
    sqlite: {
        sqlite_version: string;
        page_size_bytes: number;
        page_count: number;
        total_kb: number;
        journal_mode: string;
        index_count: number;
        tables: DiagnosticsTableRow[];
    };
    archive: ArchiveStatistics["archive"];
    thumbnails: Omit<ArchiveStatistics["thumbnails"], "path">;
    metadata: ArchiveStatistics["metadata"];
    analysis: ArchiveStatistics["analysis"];
    curation: ArchiveStatistics["curation"];
    preservation: {
        operations_by_status: Record<string, number>;
        operations_by_type: Record<string, number>;
    };
    formats: ArchiveStatistics["formats"];
    findings_by_classification: ArchiveStatistics["findings_by_classification"];
    cameras_summary: {
        distinct_normalized: number;
        distinct_raw: number;
        top_15: Array<{ name: string; count: number }>;
    };
    lenses_summary: {
        distinct_total: number;
        top_10: Array<{ name: string; count: number }>;
    };
    years: ArchiveStatistics["years"];
}

export async function getDiagnosticsExportMarkdown(): Promise<{
    markdown: string;
    report: DiagnosticsExportReport;
}> {
    return request("/api/system/diagnostics-export?format=markdown");
}

export interface MetadataBackfillStatus {
    status: "idle" | "running" | "completed" | "cancelled" | "failed";
    scope: string;
    phase: string | null;
    phase_detail: string | null;
    files_processed: number;
    total_files: number;
    progress_percent: number | null;
    items_per_second: number | null;
    eta_seconds: number | null;
    current_file: string | null;
    observations_added: number;
    gps_gained: number;
    started_at: string | null;
    completed_at: string | null;
    error: string | null;
    result: Record<string, unknown> | null;
}

export async function getMetadataBackfillStatus(): Promise<MetadataBackfillStatus> {
    return request<MetadataBackfillStatus>("/api/system/backfill-metadata");
}

export async function startMetadataBackfill(
    scope: "missing_or_heif" | "heif_only" | "all" = "missing_or_heif",
): Promise<MetadataBackfillStatus> {
    return request<MetadataBackfillStatus>("/api/system/backfill-metadata", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scope }),
    });
}

export async function cancelMetadataBackfill(): Promise<MetadataBackfillStatus> {
    return request<MetadataBackfillStatus>(
        "/api/system/backfill-metadata/cancel",
        { method: "POST" },
    );
}

export async function optimizeCatalogDatabase(): Promise<{
    optimized: boolean;
    journal_mode: string;
    database_size_bytes: number;
}> {
    return request("/api/system/maintenance/optimize", { method: "POST" });
}

export async function getSystemInfo(): Promise<SystemInfo> {
    if (FORCE_WASM) {
        return getWasmSystemInfo();
    }

    return request<SystemInfo>("/api/system");
}

export async function getUpdateStatus(refresh = false): Promise<UpdateStatus> {
    if (FORCE_WASM) {
        return {
            repo: "kreier/bilder",
            current_version: "1.0.0",
            latest_version: null,
            latest_tag: null,
            release_name: null,
            release_url: "https://github.com/kreier/bilder/releases",
            published_at: null,
            update_available: false,
            checked_at: null,
            error: "Live release checks are available on the self-hosted Bilder backend.",
            running_in_docker: false,
            trigger_enabled: false,
            trigger: {
                state: "idle",
                requested_at: null,
                target_version: null,
                updated_at: null,
                message: null,
            },
            update_command: "./scripts/update-docker.sh",
        };
    }

    return request<UpdateStatus>(
        refresh ? "/api/system/update?refresh=true" : "/api/system/update",
    );
}

export async function checkForUpdates(): Promise<UpdateStatus> {
    if (FORCE_WASM) {
        return getUpdateStatus(false);
    }

    return request<UpdateStatus>("/api/system/update/check", {
        method: "POST",
    });
}

export async function requestContainerUpdate(
    targetVersion?: string,
): Promise<UpdateStatus> {
    if (FORCE_WASM) {
        throw new Error(
            "Container updates are only available on the self-hosted Bilder backend.",
        );
    }

    return request<UpdateStatus>("/api/system/update/request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_version: targetVersion ?? null }),
    });
}

export async function getEstimateStatus(
    path?: string,
): Promise<EstimateJobStatus> {
    if (FORCE_WASM) {
        return {
            status: "idle",
            rel_path: "",
            include_hidden: false,
            folders_visited: 0,
            files_counted: 0,
            total_bytes: 0,
            current_folder: null,
            started_at: null,
            completed_at: null,
            error: null,
            result: null,
        };
    }

    if (path !== undefined) {
        const params = new URLSearchParams({ path });
        return request<EstimateJobStatus>(
            `/api/source/estimate?${params.toString()}`,
        );
    }

    return request<EstimateJobStatus>("/api/source/estimate");
}

export async function startEstimate(
    path = "",
    includeHidden = false,
): Promise<EstimateJobStatus> {
    if (FORCE_WASM) {
        throw new Error(
            "Folder estimation requires the self-hosted Bilder backend.",
        );
    }

    return request<EstimateJobStatus>("/api/source/estimate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path, include_hidden: includeHidden }),
    });
}

export async function cancelEstimate(): Promise<EstimateJobStatus> {
    return request<EstimateJobStatus>("/api/source/estimate/cancel", {
        method: "POST",
    });
}

export async function getScanJobStatus(): Promise<ScanJobStatus> {
    if (FORCE_WASM) {
        return {
            status: "idle",
            rel_path: "",
            source_name: null,
            scan_session_id: null,
            files_processed: 0,
            bytes_hashed: 0,
            current_file: null,
            phase: null,
            phase_detail: null,
            started_at: null,
            completed_at: null,
            error: null,
        };
    }

    return request<ScanJobStatus>("/api/scans/job");
}

export async function startFolderScan(
    path = "",
    includeHidden = false,
    sourceName?: string,
): Promise<ScanJobStatus> {
    if (FORCE_WASM) {
        throw new Error(
            "Folder scanning requires the self-hosted Bilder backend.",
        );
    }

    return request<ScanJobStatus>("/api/scans/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            path,
            include_hidden: includeHidden,
            source_name: sourceName ?? null,
        }),
    });
}

export async function cancelFolderScan(): Promise<ScanJobStatus> {
    return request<ScanJobStatus>("/api/scans/job/cancel", {
        method: "POST",
    });
}
