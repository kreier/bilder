import { API_BASE_URL, apiRequest, FORCE_WASM } from "./client";

export interface PhotoCardItem {
    id: number;
    status: string;
    primary_rel_path: string | null;
    primary_filename: string | null;
    scan_root_id: number | null;
    scan_root_label: string | null;
    file_count: number;
    formats: string[];
    previewable: boolean;
    captured_at: string | null;
    width: number | null;
    height: number | null;
    camera_make: string | null;
    camera_model: string | null;
    lens_model: string | null;
    title: string | null;
    description: string | null;
    rating: number | null;
    has_gps: boolean;
    gps_latitude: number | null;
    gps_longitude: number | null;
    tags: string[];
    manual_tags: string[];
    people: string[];
    collections: Array<{ id: number; name: string }>;
}

export interface SearchResponse {
    total: number;
    limit: number;
    offset: number;
    photos: PhotoCardItem[];
}

export interface CollectionItem {
    id: number;
    name: string;
    description: string | null;
    cover_photo_id: number | null;
    photo_count: number;
    created_at: string;
    updated_at: string;
}

export interface PersonItem {
    id: number;
    name: string;
    notes: string | null;
    photo_count: number;
}

export interface SearchFacets {
    years: Array<{ year: string; count: number }>;
    cameras: Array<{ name: string; count: number }>;
    formats: Array<{ format: string; count: number }>;
    sources: Array<{ id: number; label: string; path: string; count: number }>;
    tags: Array<{ name: string; count: number }>;
    people: PersonItem[];
    collections: CollectionItem[];
}

export interface TimelineResponse {
    total_photos: number;
    undated_count: number;
    years: Array<{
        year: string;
        count: number;
        months: Array<{ month: string; count: number }>;
    }>;
}

function guardWasm(): void {
    if (FORCE_WASM) {
        throw new Error(
            "Search, Timeline, and Collections require the self-hosted Bilder backend (not available in static GitHub Pages WASM mode).",
        );
    }
}

export function getPhotoPreviewUrl(
    photoId: number,
    size: "thumb" | "medium" | "full" = "thumb",
): string {
    if (size === "full") {
        return `${API_BASE_URL}/api/photos/${photoId}/preview`;
    }
    return `${API_BASE_URL}/api/photos/${photoId}/preview?size=${size}`;
}

export async function searchCatalogue(params: {
    q?: string;
    date_from?: string;
    date_to?: string;
    year?: string;
    month?: string;
    undated?: boolean;
    camera?: string;
    format?: string;
    scan_root_id?: number;
    collection_id?: number;
    tag?: string;
    person?: string;
    state?: string;
    has_gps?: boolean;
    min_rating?: number;
    sort?: string;
    limit?: number;
    offset?: number;
}): Promise<SearchResponse> {
    guardWasm();
    const qs = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
        if (value === undefined || value === null || value === "" || value === false) {
            continue;
        }
        qs.set(key, String(value));
    }
    const query = qs.toString();
    return apiRequest<SearchResponse>(query ? `/api/search?${query}` : "/api/search");
}

export async function getSearchFacets(): Promise<SearchFacets> {
    guardWasm();
    return apiRequest<SearchFacets>("/api/search/facets");
}

export async function getTimeline(): Promise<TimelineResponse> {
    guardWasm();
    return apiRequest<TimelineResponse>("/api/timeline");
}

export async function getCollections(): Promise<{ collections: CollectionItem[] }> {
    guardWasm();
    return apiRequest<{ collections: CollectionItem[] }>("/api/collections");
}

export async function createCollection(
    name: string,
    description?: string,
): Promise<CollectionItem> {
    guardWasm();
    return apiRequest<CollectionItem>("/api/collections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description: description ?? null }),
    });
}

export async function updateCollection(
    collectionId: number,
    payload: { name?: string; description?: string },
): Promise<CollectionItem> {
    guardWasm();
    return apiRequest<CollectionItem>(`/api/collections/${collectionId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });
}

export async function deleteCollection(collectionId: number): Promise<void> {
    guardWasm();
    await apiRequest(`/api/collections/${collectionId}`, { method: "DELETE" });
}

export async function addPhotosToCollection(
    collectionId: number,
    photoIds: number[],
): Promise<{ collection_id: number; added_count: number }> {
    guardWasm();
    return apiRequest(`/api/collections/${collectionId}/photos`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: photoIds }),
    });
}

export async function removePhotoFromCollection(
    collectionId: number,
    photoId: number,
): Promise<void> {
    guardWasm();
    await apiRequest(`/api/collections/${collectionId}/photos/${photoId}`, {
        method: "DELETE",
    });
}

export async function addPhotoTag(photoId: number, name: string): Promise<void> {
    guardWasm();
    await apiRequest(`/api/photos/${photoId}/tags`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
    });
}

export async function removePhotoTag(photoId: number, name: string): Promise<void> {
    guardWasm();
    await apiRequest(
        `/api/photos/${photoId}/tags/${encodeURIComponent(name)}`,
        { method: "DELETE" },
    );
}

export async function addPhotoPerson(photoId: number, name: string): Promise<void> {
    guardWasm();
    await apiRequest(`/api/photos/${photoId}/people`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
    });
}

export async function removePhotoPerson(photoId: number, name: string): Promise<void> {
    guardWasm();
    await apiRequest(
        `/api/photos/${photoId}/people/${encodeURIComponent(name)}`,
        { method: "DELETE" },
    );
}

export async function bulkAddTag(
    photoIds: number[],
    name: string,
): Promise<{ name: string; added_count: number }> {
    guardWasm();
    return apiRequest("/api/photos/bulk/tags", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: photoIds, name }),
    });
}

export async function bulkAddPerson(
    photoIds: number[],
    name: string,
): Promise<{ name: string; added_count: number }> {
    guardWasm();
    return apiRequest("/api/photos/bulk/people", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: photoIds, name }),
    });
}

export interface MapClusterItem {
    id: string;
    count: number;
    lat: number;
    lon: number;
    bounds: {
        lat_min: number;
        lat_max: number;
        lon_min: number;
        lon_max: number;
    };
    min_date: string | null;
    max_date: string | null;
    representative_photo_id: number;
}

export type MapZoomBucket = "world" | "region" | "local" | "street";

export interface MapClustersResponse {
    zoom: MapZoomBucket;
    grid_degrees: number;
    total_gps_photos: number;
    cluster_count: number;
    clusters: MapClusterItem[];
}

export async function getMapClusters(
    zoom: MapZoomBucket = "world",
): Promise<MapClustersResponse> {
    guardWasm();
    return apiRequest<MapClustersResponse>(`/api/map/clusters?zoom=${zoom}`);
}

export async function getMapPhotos(
    bounds: MapClusterItem["bounds"],
    limit = 48,
    offset = 0,
): Promise<SearchResponse> {
    guardWasm();
    const qs = new URLSearchParams({
        lat_min: String(bounds.lat_min),
        lat_max: String(bounds.lat_max),
        lon_min: String(bounds.lon_min),
        lon_max: String(bounds.lon_max),
        limit: String(limit),
        offset: String(offset),
    });
    return apiRequest<SearchResponse>(`/api/map/photos?${qs.toString()}`);
}

export interface OverviewHighlights {
    month_day: string;
    on_this_day_window: "exact" | "nearby";
    on_this_day: PhotoCardItem[];
    recent: PhotoCardItem[];
    rediscover: PhotoCardItem[];
    health: {
        active_photos: number;
        missing_photos: number;
        present_files: number;
        gps_photos: number;
        gps_percent: number;
        conflict_photos: number;
        fingerprinted_photos: number;
        analysis_percent: number;
        pending_proposals: number;
        pending_preservation: number;
        collections: number;
        tags: number;
        people: number;
        oldest_captured_at: string | null;
        newest_captured_at: string | null;
        database_size_bytes: number;
    };
}

export async function getOverviewHighlights(
    limit = 12,
): Promise<OverviewHighlights> {
    guardWasm();
    return apiRequest<OverviewHighlights>(
        `/api/overview/highlights?limit=${limit}`,
    );
}

export async function setPhotoRating(
    photoId: number,
    rating: number,
): Promise<void> {
    guardWasm();
    await apiRequest(`/api/photos/${photoId}/metadata`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            field_name: "rating",
            value: String(rating),
            note: "Rated from photo lightbox",
        }),
    });
}

export async function clearPhotoRating(photoId: number): Promise<void> {
    guardWasm();
    await apiRequest(`/api/photos/${photoId}/metadata/rating`, {
        method: "DELETE",
    });
}
