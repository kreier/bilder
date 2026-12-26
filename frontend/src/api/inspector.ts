import { apiRequest, FORCE_WASM } from "./client";

export type InspectorDataset = "auto" | "catalog" | "synthetic";

export interface InspectorDatasetOption {
    id: "catalog" | "synthetic";
    label: string;
    description: string;
    available: boolean;
    path: string | null;
    size_bytes?: number | null;
}

export interface Phase1DatabaseSummary {
    path: string;
    counts: {
        sources: number;
        scan_sessions: number;
        file_versions: number;
        source_copies: number;
        file_observations: number;
    };
}

export interface InspectorMeta {
    read_only: boolean;
    schema: string;
    default_dataset: "catalog" | "synthetic";
    datasets: InspectorDatasetOption[];
    phase1_database: Phase1DatabaseSummary | null;
}

export interface InspectorEvent {
    id: number;
    scan_run_id: number;
    scan_root_id: number;
    scan_root_label: string | null;
    scan_root_path: string;
    scan_run_status: string;
    event_type: string;
    entity_type: string | null;
    entity_id: number | null;
    rel_path: string | null;
    occurred_at: string;
    details: Record<string, unknown> | string | null;
}

export interface MetadataProvenanceEntry {
    observation_id: number;
    source_type: string;
    confidence: number;
    observation_count: number;
    distinct_extracted_values: number;
    has_conflict: boolean;
}

export interface CanonicalPhotoMetadata {
    photo_id: number;
    captured_at: string | null;
    width: number | null;
    height: number | null;
    orientation: number | null;
    camera_make: string | null;
    camera_model: string | null;
    lens_model: string | null;
    focal_length_mm: number | null;
    aperture_fnumber: number | null;
    exposure_time: string | null;
    iso: number | null;
    gps_latitude: number | null;
    gps_longitude: number | null;
    gps_altitude_m: number | null;
    title: string | null;
    description: string | null;
    rating: number | null;
    keywords: string[] | null;
    has_gps: boolean;
    has_conflicts: boolean;
    provenance: Record<string, MetadataProvenanceEntry>;
    reconciled_at: string;
}

export interface MetadataObservationItem {
    id: number;
    photo_id?: number;
    file_id?: number | null;
    file_version_id?: number | null;
    scan_run_id?: number | null;
    source_type: string;
    field_name: string;
    value_text: string;
    value_json?: unknown;
    confidence: number;
    extractor_version: string;
    evidence: Record<string, unknown> | string | null;
    observed_at: string;
    superseded_at: string | null;
}

export interface InspectorCounts {
    photos: { total: number; active: number; missing: number; quarantined: number };
    files: { total: number; present: number; missing: number; excluded: number };
    file_versions: number;
    photo_derivations: number;
    findings: { total: number; current: number; missing: number; classified: number };
    scan_roots: number;
    scan_runs: {
        total: number;
        completed: number;
        failed: number;
        running: number;
        cancelled: number;
        partial: number;
    };
    scan_events: number;
    metadata?: {
        observations: number;
        photos_with_metadata: number;
        photos_with_gps: number;
        photos_with_conflicts: number;
    };
}

export interface InspectorDashboard {
    dataset: string;
    database: string;
    database_size_bytes?: number | null;
    counts: InspectorCounts;
    latest_scan_run: {
        id: number;
        scan_root_id: number;
        scan_root_path: string;
        scan_root_label: string | null;
        status: string;
        scanner_version: string;
        config_hash: string;
        started_at: string;
        completed_at: string | null;
        duration_seconds: number | null;
        summary: Record<string, unknown> | null;
    } | null;
    recent_events: InspectorEvent[];
    highlights: {
        missing_photos: number;
        missing_files: number;
        unclassified_findings: number;
        failed_scan_runs: number;
        duplicate_hashes: number;
        hash_conflicts: number;
        multi_file_photos: number;
        multi_version_files: number;
        photos_with_metadata?: number;
        photos_with_gps?: number;
        metadata_conflicts?: number;
        metadata_observations?: number;
    };
}

export interface PhotoSummary {
    id: number;
    status: string;
    created_at: string;
    updated_at: string;
    file_count: number;
    present_file_count: number;
    missing_file_count: number;
    source_count: number;
    derivative_count: number;
    primary_rel_path: string | null;
    primary_filename: string | null;
    has_duplicates: boolean;
    has_hash_conflict: boolean;
    captured_at?: string | null;
    width?: number | null;
    height?: number | null;
    camera_make?: string | null;
    camera_model?: string | null;
    title?: string | null;
    rating?: number | null;
    has_gps?: boolean;
    has_metadata_conflicts?: boolean;
}

export interface PhotosListResponse {
    dataset: string;
    database: string;
    total: number;
    limit: number;
    offset: number;
    available_cameras?: string[];
    photos: PhotoSummary[];
}

export interface PhotoDerivationItem {
    id: number;
    photo_id: number;
    photo_status: string;
    primary_rel_path: string | null;
    derivation_type: string;
    evidence: Record<string, unknown> | string | null;
    created_at: string;
}

export interface PhotoDetailResponse {
    dataset: string;
    database: string;
    photo: {
        id: number;
        status: string;
        created_at: string;
        updated_at: string;
    };
    summary_notes: string[];
    canonical_metadata?: CanonicalPhotoMetadata | null;
    metadata_observations?: MetadataObservationItem[];
    files: Array<{
        id: number;
        scan_root_id: number;
        scan_root_label: string | null;
        scan_root_path: string;
        rel_path: string;
        filename: string;
        state: string;
        created_at: string;
        updated_at: string;
        version_count: number;
        current_version: {
            id: number;
            sha256: string;
            size_bytes: number;
            filesystem_mtime: string;
            observed_at: string;
        } | null;
    }>;
    derivations: {
        sources: PhotoDerivationItem[];
        derivatives: PhotoDerivationItem[];
    };
    promoted_findings: Array<{
        id: number;
        rel_path: string;
        state: string;
        classification: string | null;
        classified_file_id: number;
        scan_run_id: number;
        discovered_at: string;
    }>;
    hash_conflicts: Array<{
        file_version_id: number;
        sha256: string;
        size_bytes: number;
        file_id: number;
        rel_path: string;
        file_state: string;
        photo_id: number;
        photo_status: string;
    }>;
    events: InspectorEvent[];
}

export interface FileSummary {
    id: number;
    photo_id: number;
    photo_status: string;
    scan_root_id: number;
    scan_root_label: string | null;
    scan_root_path: string;
    rel_path: string;
    filename: string;
    state: string;
    created_at: string;
    updated_at: string;
    version_count: number;
    current_version: {
        id: number;
        sha256: string;
        size_bytes: number;
        filesystem_mtime: string;
    } | null;
}

export interface FilesListResponse {
    dataset: string;
    database: string;
    total: number;
    limit: number;
    offset: number;
    files: FileSummary[];
}

export interface FileDetailResponse {
    dataset: string;
    database: string;
    file: {
        id: number;
        photo_id: number;
        photo_status: string;
        scan_root_id: number;
        scan_root_label: string | null;
        scan_root_path: string;
        rel_path: string;
        filename: string;
        state: string;
        created_at: string;
        updated_at: string;
    };
    current_version: {
        id: number;
        version_number: number;
        is_current: boolean;
        sha256: string;
        size_bytes: number;
        size_delta_bytes: number | null;
        filesystem_mtime: string;
        observed_at: string;
    } | null;
    versions: Array<{
        id: number;
        version_number: number;
        is_current: boolean;
        sha256: string;
        size_bytes: number;
        size_delta_bytes: number | null;
        filesystem_mtime: string;
        observed_at: string;
    }>;
    sibling_files: Array<{
        id: number;
        rel_path: string;
        filename: string;
        state: string;
        scan_root_label: string | null;
        current_sha256: string | null;
        current_size_bytes: number | null;
    }>;
    promoted_from_finding: {
        id: number;
        scan_run_id: number;
        rel_path: string;
        state: string;
        classification: string | null;
        evidence: Record<string, unknown> | string | null;
        discovered_at: string;
    } | null;
    events: InspectorEvent[];
}

export interface FileVersionSummary {
    id: number;
    file_id: number;
    photo_id: number;
    photo_status: string;
    scan_root_id: number;
    scan_root_label: string | null;
    rel_path: string;
    filename: string;
    file_state: string;
    sha256: string;
    size_bytes: number;
    filesystem_mtime: string;
    observed_at: string;
    is_current_for_file: boolean;
    same_hash_file_count: number;
    same_hash_photo_count: number;
    has_cross_photo_conflict: boolean;
}

export interface FileVersionsListResponse {
    dataset: string;
    database: string;
    total: number;
    limit: number;
    offset: number;
    file_versions: FileVersionSummary[];
}

export interface FileVersionDetailResponse {
    dataset: string;
    database: string;
    file_version: {
        id: number;
        file_id: number;
        photo_id: number;
        photo_status: string;
        scan_root_id: number;
        scan_root_label: string | null;
        scan_root_path: string;
        rel_path: string;
        filename: string;
        file_state: string;
        sha256: string;
        size_bytes: number;
        filesystem_mtime: string;
        observed_at: string;
        is_current_for_file: boolean;
    };
    has_cross_photo_conflict: boolean;
    distinct_photo_count: number;
    same_sha256_versions: Array<{
        id: number;
        file_id: number;
        photo_id: number;
        photo_status: string;
        scan_root_id: number;
        scan_root_label: string | null;
        rel_path: string;
        filename: string;
        file_state: string;
        size_bytes: number;
        filesystem_mtime: string;
        observed_at: string;
        is_selected: boolean;
    }>;
    file_version_history: Array<{
        id: number;
        sha256: string;
        size_bytes: number;
        filesystem_mtime: string;
        observed_at: string;
        is_current: boolean;
        is_selected: boolean;
    }>;
    metadata_observations?: MetadataObservationItem[];
    events: InspectorEvent[];
}

export interface FindingSummary {
    id: number;
    scan_run_id: number;
    scan_run_status: string;
    scan_root_id: number;
    scan_root_label: string | null;
    scan_root_path: string;
    rel_path: string;
    filename: string;
    state: string;
    classification: string | null;
    classified_file_id: number | null;
    classified_photo_id: number | null;
    classified_file_rel_path: string | null;
    evidence: Record<string, unknown> | string | null;
    discovered_at: string;
}

export interface FindingsListResponse {
    dataset: string;
    database: string;
    total: number;
    limit: number;
    offset: number;
    available_classifications: string[];
    findings: FindingSummary[];
}

export interface FindingDetailResponse {
    dataset: string;
    database: string;
    finding: {
        id: number;
        scan_run_id: number;
        scan_run_status: string;
        scan_run_started_at: string;
        scan_root_id: number;
        scan_root_label: string | null;
        scan_root_path: string;
        rel_path: string;
        filename: string;
        state: string;
        classification: string | null;
        evidence: Record<string, unknown> | string | null;
        discovered_at: string;
    };
    promoted_file: {
        id: number;
        rel_path: string;
        state: string;
        photo_id: number;
        photo_status: string;
    } | null;
    events: InspectorEvent[];
}

export interface ScanRootSummary {
    id: number;
    path: string;
    label: string | null;
    is_active: boolean;
    config: Record<string, unknown> | null;
    config_hash: string | null;
    created_at: string;
    retired_at: string | null;
    file_count: number;
    present_file_count: number;
    missing_file_count: number;
    finding_count: number;
    run_count: number;
    latest_run: {
        id: number;
        status: string;
        scanner_version: string;
        started_at: string;
        completed_at: string | null;
    } | null;
}

export interface ScanRootsListResponse {
    dataset: string;
    database: string;
    total: number;
    scan_roots: ScanRootSummary[];
}

export interface ScanRootDetailResponse {
    dataset: string;
    database: string;
    scan_root: {
        id: number;
        path: string;
        label: string | null;
        is_active: boolean;
        config: Record<string, unknown> | null;
        config_hash: string | null;
        created_at: string;
        retired_at: string | null;
    };
    counts: {
        files: { total: number; present: number; missing: number; excluded: number };
        findings: { total: number; current: number; missing: number; classified: number };
    };
    scan_runs: Array<{
        id: number;
        status: string;
        scanner_version: string;
        config_hash: string;
        started_at: string;
        completed_at: string | null;
        duration_seconds: number | null;
        summary: Record<string, unknown> | null;
        event_count: number;
    }>;
}

export interface ScanRunSummary {
    id: number;
    scan_root_id: number;
    scan_root_label: string | null;
    scan_root_path: string;
    status: string;
    scanner_version: string;
    config_hash: string;
    started_at: string;
    completed_at: string | null;
    duration_seconds: number | null;
    summary: Record<string, unknown> | null;
    event_count: number;
    issue_event_count: number;
}

export interface ScanRunsListResponse {
    dataset: string;
    database: string;
    total: number;
    limit: number;
    offset: number;
    scan_runs: ScanRunSummary[];
}

export interface ScanRunDetailResponse {
    dataset: string;
    database: string;
    scan_run: {
        id: number;
        scan_root_id: number;
        scan_root_label: string | null;
        scan_root_path: string;
        status: string;
        scanner_version: string;
        config_snapshot: Record<string, unknown> | null;
        config_hash: string;
        started_at: string;
        completed_at: string | null;
        duration_seconds: number | null;
        summary: Record<string, unknown> | null;
    };
    event_counts_by_type: Record<string, number>;
    findings: Array<{
        id: number;
        rel_path: string;
        filename: string;
        state: string;
        classification: string | null;
        classified_file_id: number | null;
        discovered_at: string;
    }>;
    events: InspectorEvent[];
}

export interface EventsListResponse {
    dataset: string;
    database: string;
    total: number;
    limit: number;
    offset: number;
    available_event_types: string[];
    available_entity_types: string[];
    events: InspectorEvent[];
}

export interface DatabaseTableStructure {
    name: string;
    row_count: number;
    column_count: number;
    columns: string[];
    index_count: number;
    table_bytes: number | null;
    index_bytes: number | null;
    total_bytes: number | null;
}

export interface DatabaseStructureInfo {
    sqlite_version: string;
    page_size: number;
    page_count: number;
    freelist_count: number;
    allocated_bytes: number;
    journal_mode: string;
    dbstat_available: boolean;
    table_count: number;
    index_count: number;
    total_rows: number;
    tables: DatabaseTableStructure[];
}

export interface ConfigurationViewResponse {
    dataset: string;
    database: string;
    database_size_bytes?: number | null;
    scan_roots: Array<{
        id: number;
        path: string;
        label: string | null;
        is_active: boolean;
        config: Record<string, unknown> | null;
        config_hash: string | null;
        created_at: string;
        retired_at: string | null;
    }>;
    historical_snapshots: Array<{
        config_hash: string;
        config_snapshot: Record<string, unknown> | null;
        scan_runs: Array<{
            id: number;
            scan_root_id: number;
            scan_root_label: string | null;
            scan_root_path: string;
            status: string;
            scanner_version: string;
            started_at: string;
            completed_at: string | null;
        }>;
    }>;
    database_structure?: DatabaseStructureInfo;
}

function buildQuery(params: Record<string, string | number | boolean | undefined | null>): string {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
        if (value === undefined || value === null || value === "") {
            continue;
        }
        search.set(key, String(value));
    }
    const qs = search.toString();
    return qs ? `?${qs}` : "";
}

function guardWasm(): void {
    if (FORCE_WASM) {
        throw new Error(
            "The Data Inspector requires the self-hosted Bilder FastAPI backend (not available in static GitHub Pages WASM mode).",
        );
    }
}

export async function getInspectorMeta(): Promise<InspectorMeta> {
    guardWasm();
    return apiRequest<InspectorMeta>("/api/inspector/meta");
}

export async function getInspectorDashboard(
    dataset: InspectorDataset = "auto",
): Promise<InspectorDashboard> {
    guardWasm();
    return apiRequest<InspectorDashboard>(
        `/api/inspector/dashboard${buildQuery({ dataset })}`,
    );
}

export async function getInspectorPhotos(params: {
    dataset?: InspectorDataset;
    status?: string;
    search?: string;
    camera?: string;
    has_gps?: boolean;
    has_conflicts?: boolean;
    limit?: number;
    offset?: number;
}): Promise<PhotosListResponse> {
    guardWasm();
    return apiRequest<PhotosListResponse>(
        `/api/inspector/photos${buildQuery({
            ...params,
            has_gps: params.has_gps ? "true" : undefined,
            has_conflicts: params.has_conflicts ? "true" : undefined,
        })}`,
    );
}

export async function setManualPhotoMetadata(
    photoId: number,
    payload: { field_name: string; value: string; note?: string },
): Promise<{ observation_id: number; canonical_metadata: CanonicalPhotoMetadata }> {
    guardWasm();
    return apiRequest<{
        observation_id: number;
        canonical_metadata: CanonicalPhotoMetadata;
    }>(`/api/photos/${photoId}/metadata`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });
}

export async function revertManualPhotoMetadata(
    photoId: number,
    fieldName: string,
): Promise<{ reverted_count: number; canonical_metadata: CanonicalPhotoMetadata }> {
    guardWasm();
    return apiRequest<{
        reverted_count: number;
        canonical_metadata: CanonicalPhotoMetadata;
    }>(`/api/photos/${photoId}/metadata/${encodeURIComponent(fieldName)}`, {
        method: "DELETE",
    });
}

export async function getInspectorPhotoDetail(
    photoId: number,
    dataset: InspectorDataset = "auto",
): Promise<PhotoDetailResponse> {
    guardWasm();
    return apiRequest<PhotoDetailResponse>(
        `/api/inspector/photos/${photoId}${buildQuery({ dataset })}`,
    );
}

export async function getInspectorFiles(params: {
    dataset?: InspectorDataset;
    state?: string;
    scan_root_id?: number;
    search?: string;
    limit?: number;
    offset?: number;
}): Promise<FilesListResponse> {
    guardWasm();
    return apiRequest<FilesListResponse>(
        `/api/inspector/files${buildQuery(params)}`,
    );
}

export async function getInspectorFileDetail(
    fileId: number,
    dataset: InspectorDataset = "auto",
): Promise<FileDetailResponse> {
    guardWasm();
    return apiRequest<FileDetailResponse>(
        `/api/inspector/files/${fileId}${buildQuery({ dataset })}`,
    );
}

export async function getInspectorFileVersions(params: {
    dataset?: InspectorDataset;
    sha256?: string;
    search?: string;
    duplicates_only?: boolean;
    limit?: number;
    offset?: number;
}): Promise<FileVersionsListResponse> {
    guardWasm();
    return apiRequest<FileVersionsListResponse>(
        `/api/inspector/file-versions${buildQuery({
            ...params,
            duplicates_only: params.duplicates_only ? "true" : undefined,
        })}`,
    );
}

export async function getInspectorFileVersionDetail(
    versionId: number,
    dataset: InspectorDataset = "auto",
): Promise<FileVersionDetailResponse> {
    guardWasm();
    return apiRequest<FileVersionDetailResponse>(
        `/api/inspector/file-versions/${versionId}${buildQuery({ dataset })}`,
    );
}

export async function getInspectorFindings(params: {
    dataset?: InspectorDataset;
    state?: string;
    classification?: string;
    scan_root_id?: number;
    search?: string;
    limit?: number;
    offset?: number;
}): Promise<FindingsListResponse> {
    guardWasm();
    return apiRequest<FindingsListResponse>(
        `/api/inspector/findings${buildQuery(params)}`,
    );
}

export async function getInspectorFindingDetail(
    findingId: number,
    dataset: InspectorDataset = "auto",
): Promise<FindingDetailResponse> {
    guardWasm();
    return apiRequest<FindingDetailResponse>(
        `/api/inspector/findings/${findingId}${buildQuery({ dataset })}`,
    );
}

export async function getInspectorScanRoots(
    dataset: InspectorDataset = "auto",
): Promise<ScanRootsListResponse> {
    guardWasm();
    return apiRequest<ScanRootsListResponse>(
        `/api/inspector/scan-roots${buildQuery({ dataset })}`,
    );
}

export async function getInspectorScanRootDetail(
    rootId: number,
    dataset: InspectorDataset = "auto",
): Promise<ScanRootDetailResponse> {
    guardWasm();
    return apiRequest<ScanRootDetailResponse>(
        `/api/inspector/scan-roots/${rootId}${buildQuery({ dataset })}`,
    );
}

export async function getInspectorScanRuns(params: {
    dataset?: InspectorDataset;
    status?: string;
    scan_root_id?: number;
    limit?: number;
    offset?: number;
}): Promise<ScanRunsListResponse> {
    guardWasm();
    return apiRequest<ScanRunsListResponse>(
        `/api/inspector/scan-runs${buildQuery(params)}`,
    );
}

export async function getInspectorScanRunDetail(
    runId: number,
    dataset: InspectorDataset = "auto",
): Promise<ScanRunDetailResponse> {
    guardWasm();
    return apiRequest<ScanRunDetailResponse>(
        `/api/inspector/scan-runs/${runId}${buildQuery({ dataset })}`,
    );
}

export async function getInspectorEvents(params: {
    dataset?: InspectorDataset;
    scan_run_id?: number;
    scan_root_id?: number;
    event_type?: string;
    entity_type?: string;
    search?: string;
    since?: string;
    until?: string;
    limit?: number;
    offset?: number;
}): Promise<EventsListResponse> {
    guardWasm();
    return apiRequest<EventsListResponse>(
        `/api/inspector/events${buildQuery(params)}`,
    );
}

export async function getInspectorConfiguration(
    dataset: InspectorDataset = "auto",
): Promise<ConfigurationViewResponse> {
    guardWasm();
    return apiRequest<ConfigurationViewResponse>(
        `/api/inspector/configuration${buildQuery({ dataset })}`,
    );
}
