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

const API_BASE_URL = resolveApiBaseUrl();

// Static GitHub Pages builds opt into in-browser SQLite WASM via VITE_FORCE_WASM=true.
const FORCE_WASM = import.meta.env.VITE_FORCE_WASM === "true";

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
}

export interface Overview {
    database: string;
    counts: {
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

export interface FolderEntry {
    name: string;
    rel_path: string;
    modified_at: string | null;
}

export interface FolderListing {
    rel_path: string;
    parent_path: string | null;
    folders: FolderEntry[];
    folder_count: number;
    file_count: number;
    hidden_count: number;
}

export interface FolderResponse {
    source: SourceStatus;
    listing: FolderListing;
}

export interface SystemInfo {
    application: string;
    version: string;
    database: string;
    base_path: string;
    static_ui_enabled: boolean;
    source: SourceStatus;
}

export interface HealthInfo {
    status: string;
    application: string;
    version?: string;
    mode?: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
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

export async function getSystemInfo(): Promise<SystemInfo> {
    if (FORCE_WASM) {
        return getWasmSystemInfo();
    }

    return request<SystemInfo>("/api/system");
}
