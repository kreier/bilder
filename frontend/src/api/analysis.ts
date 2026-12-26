import { apiRequest, FORCE_WASM } from "./client";

export interface AnalysisPhotoBrief {
    id: number;
    status: string;
    primary_rel_path: string | null;
    primary_filename: string | null;
    scan_root_label: string | null;
    previewable: boolean;
    captured_at: string | null;
    width: number | null;
    height: number | null;
    camera_model: string | null;
    title: string | null;
    has_gps: boolean;
}

export interface AnalysisSummary {
    analyzer_version: string;
    decoder: string;
    pillow_available: boolean;
    total_active_photos: number;
    fingerprinted_photos: number;
    coverage_percent: number;
    last_analyzed_at: string | null;
    clusters: {
        total: number;
        by_type: Record<string, number>;
    };
    proposals: {
        total: number;
        by_status: Record<string, number>;
        pending_by_type: Record<string, number>;
    };
    thumbnail_cache?: {
        path: string;
        enabled: boolean;
        format: string;
        file_count: number;
        total_bytes: number;
    };
}

export interface AnalysisJobStatus {
    status: "idle" | "running" | "completed" | "cancelled" | "failed";
    phase: string | null;
    phase_detail: string | null;
    photos_processed: number;
    total_photos: number;
    progress_percent?: number | null;
    items_per_second?: number | null;
    eta_seconds?: number | null;
    current_photo: string | null;
    started_at: string | null;
    completed_at: string | null;
    error: string | null;
    result: Record<string, unknown> | null;
}

export interface AnalysisProposal {
    id: number;
    proposal_type:
        | "visual_duplicate"
        | "metadata_date_from_filename"
        | "metadata_conflict_resolution"
        | "collection_suggestion"
        | "person_tag_suggestion";
    status: "pending" | "accepted" | "dismissed" | "superseded";
    photo_id: number;
    related_photo_id: number | null;
    cluster_id: number | null;
    confidence: number;
    title: string;
    reason: string;
    payload: Record<string, unknown>;
    analyzer_version: string;
    created_at: string;
    decided_at: string | null;
    decided_by: string | null;
    photo: AnalysisPhotoBrief | null;
    related_photo: AnalysisPhotoBrief | null;
}

export interface AnalysisProposalsResponse {
    total: number;
    limit: number;
    offset: number;
    proposals: AnalysisProposal[];
}

export interface AnalysisClusterMember {
    photo_id: number;
    distance: number | null;
    similarity: number | null;
    photo: AnalysisPhotoBrief | null;
}

export interface AnalysisCluster {
    id: number;
    cluster_type: "visual_similarity" | "burst" | "event";
    label: string;
    summary: string | null;
    representative_photo_id: number | null;
    avg_similarity: number | null;
    started_at: string | null;
    ended_at: string | null;
    member_count: number;
    members: AnalysisClusterMember[];
}

export interface AnalysisClustersResponse {
    total: number;
    limit: number;
    offset: number;
    clusters: AnalysisCluster[];
}

export interface SimilarPhotoMatch {
    photo_id: number;
    phash_distance: number;
    dhash_distance: number;
    effective_distance: number;
    similarity: number;
    photo: AnalysisPhotoBrief | null;
}

export interface SimilarPhotosResponse {
    photo_id: number;
    photo: AnalysisPhotoBrief | null;
    phash_64: string;
    dhash_64: string;
    total_matches: number;
    matches: SimilarPhotoMatch[];
}

export async function getAnalysisSummary(): Promise<AnalysisSummary> {
    if (FORCE_WASM) {
        return {
            analyzer_version: "wasm-demo",
            decoder: "unavailable",
            pillow_available: false,
            total_active_photos: 0,
            fingerprinted_photos: 0,
            coverage_percent: 0,
            last_analyzed_at: null,
            clusters: { total: 0, by_type: {} },
            proposals: { total: 0, by_status: {}, pending_by_type: {} },
        };
    }
    return apiRequest<AnalysisSummary>("/api/analysis/summary");
}

export async function getAnalysisJobStatus(): Promise<AnalysisJobStatus> {
    if (FORCE_WASM) {
        return {
            status: "idle",
            phase: null,
            phase_detail: null,
            photos_processed: 0,
            total_photos: 0,
            current_photo: null,
            started_at: null,
            completed_at: null,
            error: null,
            result: null,
        };
    }
    return apiRequest<AnalysisJobStatus>("/api/analysis/job");
}

export async function startAnalysisJob(options?: {
    max_hamming?: number;
    recompute_signatures?: boolean;
    warm_thumbnails?: boolean;
    year?: string;
    path_prefix?: string;
    workers?: number;
}): Promise<AnalysisJobStatus> {
    return apiRequest<AnalysisJobStatus>("/api/analysis/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            max_hamming: options?.max_hamming ?? 10,
            recompute_signatures: options?.recompute_signatures ?? false,
            warm_thumbnails: options?.warm_thumbnails ?? false,
            year: options?.year?.trim() || null,
            path_prefix: options?.path_prefix?.trim() || null,
            workers: options?.workers ?? 2,
            sync: false,
        }),
    });
}

export async function cancelAnalysisJob(): Promise<AnalysisJobStatus> {
    return apiRequest<AnalysisJobStatus>("/api/analysis/job/cancel", {
        method: "POST",
    });
}

export async function getAnalysisProposals(params?: {
    status?: string;
    proposal_type?: string;
    limit?: number;
    offset?: number;
}): Promise<AnalysisProposalsResponse> {
    if (FORCE_WASM) {
        return { total: 0, limit: 50, offset: 0, proposals: [] };
    }
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.proposal_type) qs.set("proposal_type", params.proposal_type);
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    const q = qs.toString();
    return apiRequest<AnalysisProposalsResponse>(
        q ? `/api/analysis/proposals?${q}` : "/api/analysis/proposals",
    );
}

export async function decideAnalysisProposal(
    proposalId: number,
    action: "accept" | "dismiss",
    chosenValue?: string,
): Promise<{
    proposal_id: number;
    status: string;
    result: Record<string, unknown>;
}> {
    return apiRequest(`/api/analysis/proposals/${proposalId}/decide`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            action,
            chosen_value: chosenValue ?? null,
        }),
    });
}

export async function bulkDecideAnalysisProposals(payload: {
    action: "accept" | "dismiss";
    proposal_ids?: number[];
    proposal_type?: string;
    max_phash_distance?: number;
}): Promise<{
    action: string;
    matched_count: number;
    decided_count: number;
    error_count: number;
}> {
    return apiRequest("/api/analysis/proposals/bulk-decide", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });
}

export async function getAnalysisClusters(params?: {
    cluster_type?: string;
    limit?: number;
    offset?: number;
}): Promise<AnalysisClustersResponse> {
    if (FORCE_WASM) {
        return { total: 0, limit: 40, offset: 0, clusters: [] };
    }
    const qs = new URLSearchParams();
    if (params?.cluster_type) qs.set("cluster_type", params.cluster_type);
    if (params?.limit) qs.set("limit", String(params.limit));
    if (params?.offset) qs.set("offset", String(params.offset));
    const q = qs.toString();
    return apiRequest<AnalysisClustersResponse>(
        q ? `/api/analysis/clusters?${q}` : "/api/analysis/clusters",
    );
}

export async function findSimilarPhotos(
    photoId: number,
    maxDistance = 16,
): Promise<SimilarPhotosResponse> {
    return apiRequest<SimilarPhotosResponse>(
        `/api/analysis/photos/${photoId}/similar?max_distance=${maxDistance}`,
    );
}
