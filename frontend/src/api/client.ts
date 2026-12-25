import { getWasmHealth, getWasmOverview } from "./wasm";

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

async function request<T>(path: string): Promise<T> {
    const response = await fetch(`${API_BASE_URL}${path}`);

    if (!response.ok) {
        throw new Error(
            `API request failed: ${response.status} ${response.statusText}`,
        );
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

export async function getHealth(): Promise<{
    status: string;
    application: string;
    mode?: string;
}> {
    if (FORCE_WASM) {
        return getWasmHealth();
    }

    try {
        return await request("/api/health");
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
