import { useCallback, useEffect, useState } from "react";

import {
    getInspectorMeta,
    type InspectorDataset,
    type InspectorMeta,
} from "../api/inspector";
import { ConfigurationView } from "./inspector/ConfigurationView";
import { DashboardView } from "./inspector/DashboardView";
import { EventsView } from "./inspector/EventsView";
import { FilesView } from "./inspector/FilesView";
import { FileVersionsView } from "./inspector/FileVersionsView";
import { FindingsView } from "./inspector/FindingsView";
import { PhotosView } from "./inspector/PhotosView";
import { ScanRootsView } from "./inspector/ScanRootsView";
import { ScanRunsView } from "./inspector/ScanRunsView";
import {
    cardStyle,
    ErrorBanner,
    inputStyle,
    monoStyle,
    StatusBadge,
    type InspectorRoute,
    type InspectorTab,
} from "./inspector/shared";

const INSPECTOR_TABS: Array<{ id: InspectorTab; label: string }> = [
    { id: "dashboard", label: "Dashboard" },
    { id: "photos", label: "Photos" },
    { id: "files", label: "Files" },
    { id: "file-versions", label: "FileVersions" },
    { id: "findings", label: "Findings" },
    { id: "scan-roots", label: "Scan Roots" },
    { id: "scan-runs", label: "Scan Runs" },
    { id: "events", label: "Events" },
    { id: "configuration", label: "Configuration" },
];

const VALID_TABS = new Set<InspectorTab>(INSPECTOR_TABS.map((t) => t.id));

function parseInspectorHash(): InspectorRoute {
    const raw = window.location.hash.replace(/^#\/?/, "");
    const [pathPart, queryPart] = raw.split("?");
    const segments = pathPart
        .split("/")
        .map((s) => s.trim())
        .filter(Boolean);

    const params: Record<string, string> = {};
    if (queryPart) {
        const qs = new URLSearchParams(queryPart);
        qs.forEach((value, key) => {
            params[key] = value;
        });
    }

    if (segments[0]?.toLowerCase() !== "database") {
        return { tab: "dashboard", params };
    }

    const tabCandidate = segments[1]?.toLowerCase() as InspectorTab | undefined;
    const tab: InspectorTab =
        tabCandidate && VALID_TABS.has(tabCandidate)
            ? tabCandidate
            : "dashboard";

    let id: number | undefined;
    if (segments[2] && /^\d+$/.test(segments[2])) {
        id = Number(segments[2]);
    }

    return { tab, id, params };
}

function buildInspectorHash(
    tab: InspectorTab,
    id?: number,
    params?: Record<string, string>,
): string {
    let base = tab === "dashboard" && id === undefined ? "#/database" : `#/database/${tab}`;
    if (id !== undefined) {
        base = `${base}/${id}`;
    }
    if (params) {
        const qs = new URLSearchParams();
        for (const [key, value] of Object.entries(params)) {
            if (value) {
                qs.set(key, value);
            }
        }
        const query = qs.toString();
        if (query) {
            base = `${base}?${query}`;
        }
    }
    return base;
}

function Database() {
    const [route, setRoute] = useState<InspectorRoute>(() =>
        parseInspectorHash(),
    );
    const [meta, setMeta] = useState<InspectorMeta | null>(null);
    const [dataset, setDataset] = useState<InspectorDataset>("auto");
    const [metaError, setMetaError] = useState<string | null>(null);

    useEffect(() => {
        const onHashChange = () => {
            setRoute(parseInspectorHash());
        };
        window.addEventListener("hashchange", onHashChange);
        return () => window.removeEventListener("hashchange", onHashChange);
    }, []);

    useEffect(() => {
        let active = true;
        getInspectorMeta()
            .then((result) => {
                if (!active) {
                    return;
                }
                setMetaError(null);
                setMeta(result);
                setDataset(result.default_dataset);
            })
            .catch((err: unknown) => {
                if (!active) {
                    return;
                }
                setMetaError(
                    err instanceof Error
                        ? err.message
                        : "Could not initialize the Data Inspector.",
                );
            });
        return () => {
            active = false;
        };
    }, []);

    const navigateInspector = useCallback(
        (
            tab: InspectorTab,
            id?: number,
            params?: Record<string, string>,
        ) => {
            const nextRoute: InspectorRoute = { tab, id, params };
            setRoute(nextRoute);
            const targetHash = buildInspectorHash(tab, id, params);
            if (window.location.hash !== targetHash) {
                window.location.hash = targetHash;
            }
        },
        [],
    );

    const handleDatasetChange = (next: InspectorDataset) => {
        setDataset(next);
        // Reset entity detail selection when switching datasets to avoid mismatched IDs.
        if (route.id !== undefined) {
            navigateInspector(route.tab);
        }
    };

    const renderView = () => {
        const p = route.params ?? {};
        switch (route.tab) {
            case "dashboard":
                return (
                    <DashboardView
                        key={`dashboard:${dataset}`}
                        dataset={dataset}
                        onNavigate={navigateInspector}
                    />
                );
            case "photos":
                return (
                    <PhotosView
                        key={`photos:${dataset}:${route.id ?? "list"}:${p.status ?? ""}:${p.has_gps ?? ""}:${p.has_conflicts ?? ""}`}
                        dataset={dataset}
                        selectedId={route.id}
                        initialStatus={p.status ?? ""}
                        initialHasGps={p.has_gps === "true"}
                        initialHasConflicts={p.has_conflicts === "true"}
                        onNavigate={navigateInspector}
                    />
                );
            case "files":
                return (
                    <FilesView
                        key={`files:${dataset}:${route.id ?? "list"}:${p.state ?? ""}:${p.scan_root_id ?? ""}`}
                        dataset={dataset}
                        selectedId={route.id}
                        initialState={p.state ?? ""}
                        initialRootId={p.scan_root_id ?? ""}
                        onNavigate={navigateInspector}
                    />
                );
            case "file-versions":
                return (
                    <FileVersionsView
                        key={`fv:${dataset}:${route.id ?? "list"}:${p.duplicates_only ?? ""}`}
                        dataset={dataset}
                        selectedId={route.id}
                        initialDuplicatesOnly={p.duplicates_only === "true"}
                        onNavigate={navigateInspector}
                    />
                );
            case "findings":
                return (
                    <FindingsView
                        key={`findings:${dataset}:${route.id ?? "list"}:${p.state ?? ""}`}
                        dataset={dataset}
                        selectedId={route.id}
                        initialState={p.state ?? ""}
                        onNavigate={navigateInspector}
                    />
                );
            case "scan-roots":
                return (
                    <ScanRootsView
                        key={`roots:${dataset}:${route.id ?? "list"}`}
                        dataset={dataset}
                        selectedId={route.id}
                        onNavigate={navigateInspector}
                    />
                );
            case "scan-runs":
                return (
                    <ScanRunsView
                        key={`runs:${dataset}:${route.id ?? "list"}:${p.status ?? ""}`}
                        dataset={dataset}
                        selectedId={route.id}
                        initialStatus={p.status ?? ""}
                        onNavigate={navigateInspector}
                    />
                );
            case "events":
                return (
                    <EventsView
                        key={`events:${dataset}:${p.event_type ?? ""}:${p.scan_run_id ?? ""}`}
                        dataset={dataset}
                        initialEventType={p.event_type ?? ""}
                        initialScanRunId={p.scan_run_id ?? ""}
                        onNavigate={navigateInspector}
                    />
                );
            case "configuration":
                return (
                    <ConfigurationView
                        key={`config:${dataset}`}
                        dataset={dataset}
                        onNavigate={navigateInspector}
                    />
                );
        }
    };

    const activeDatasetMeta = meta?.datasets.find((d) => d.id === dataset);

    return (
        <section>
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "16px",
                    marginBottom: "20px",
                    flexWrap: "wrap",
                }}
            >
                <div>
                    <div
                        style={{
                            display: "flex",
                            alignItems: "center",
                            gap: "10px",
                            flexWrap: "wrap",
                        }}
                    >
                        <h1
                            style={{
                                margin: 0,
                                fontSize: "32px",
                                lineHeight: 1.2,
                            }}
                        >
                            Database
                        </h1>
                        <StatusBadge value="active" label="Read-Only" />
                    </div>
                    <p
                        style={{
                            margin: "8px 0 0",
                            color: "var(--text-muted)",
                            fontSize: "14.5px",
                        }}
                    >
                        Read-only microscope into the ADR 0001 relational SQLite
                        catalogue — trace Photos, Files, FileVersions,
                        Derivations, Findings, ScanRuns, and Audit Events.
                    </p>
                </div>

                {meta && meta.datasets.length > 1 && (
                    <div
                        style={{
                            display: "flex",
                            flexDirection: "column",
                            alignItems: "flex-end",
                            gap: "4px",
                        }}
                    >
                        <label
                            style={{
                                fontSize: "11.5px",
                                fontWeight: 700,
                                textTransform: "uppercase",
                                letterSpacing: "0.05em",
                                color: "var(--text-muted)",
                            }}
                        >
                            Inspected Dataset
                        </label>
                        <select
                            aria-label="Inspected dataset"
                            value={dataset}
                            onChange={(e) =>
                                handleDatasetChange(
                                    e.target.value as InspectorDataset,
                                )
                            }
                            style={inputStyle}
                        >
                            {meta.datasets.map((opt) => (
                                <option
                                    key={opt.id}
                                    value={opt.id}
                                    disabled={!opt.available}
                                >
                                    {opt.label}
                                    {!opt.available ? " (not configured)" : ""}
                                </option>
                            ))}
                        </select>
                    </div>
                )}
            </div>

            {metaError && <ErrorBanner message={metaError} />}

            {meta && !metaError && (
                <>
                    {dataset === "synthetic" && (
                        <div
                            style={{
                                ...cardStyle,
                                padding: "12px 16px",
                                marginBottom: "18px",
                                background: "var(--warn-bg)",
                                borderColor: "var(--warn-border)",
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                gap: "12px",
                                flexWrap: "wrap",
                                fontSize: "13px",
                                color: "var(--warn-fg)",
                            }}
                        >
                            <div>
                                <strong>Synthetic Test Fixture (Demo):</strong>{" "}
                                {activeDatasetMeta?.description} Switch back to{" "}
                                <strong>Live Catalogue</strong> above to
                                inspect your real scans.
                            </div>
                        </div>
                    )}

                    {dataset === "catalog" && activeDatasetMeta?.path && (
                        <div
                            style={{
                                marginBottom: "14px",
                                fontSize: "12.5px",
                                color: "var(--text-muted)",
                            }}
                        >
                            Inspecting live catalogue:{" "}
                            <code style={monoStyle}>
                                {activeDatasetMeta.path}
                            </code>
                            {activeDatasetMeta.size_bytes !== null &&
                                activeDatasetMeta.size_bytes !== undefined && (
                                    <span
                                        style={{
                                            marginLeft: "10px",
                                            fontWeight: 600,
                                            color: "var(--text-secondary)",
                                        }}
                                    >
                                        ·{" "}
                                        {(
                                            activeDatasetMeta.size_bytes / 1024
                                        ).toLocaleString(undefined, {
                                            maximumFractionDigits: 1,
                                        })}{" "}
                                        KB
                                        {activeDatasetMeta.size_bytes >=
                                            1024 * 1024 &&
                                            ` (${(
                                                activeDatasetMeta.size_bytes /
                                                (1024 * 1024)
                                            ).toFixed(2)} MB)`}
                                    </span>
                                )}
                        </div>
                    )}

                    <div
                        role="tablist"
                        aria-label="Data Inspector views"
                        style={{
                            display: "flex",
                            gap: "4px",
                            flexWrap: "wrap",
                            borderBottom: "1px solid var(--border)",
                            marginBottom: "22px",
                            paddingBottom: "8px",
                        }}
                    >
                        {INSPECTOR_TABS.map((tab) => {
                            const active = route.tab === tab.id;
                            return (
                                <button
                                    key={tab.id}
                                    role="tab"
                                    type="button"
                                    aria-selected={active}
                                    className={
                                        active
                                            ? "bilder-inspector-tab is-active"
                                            : "bilder-inspector-tab"
                                    }
                                    onClick={() => navigateInspector(tab.id)}
                                >
                                    {tab.label}
                                </button>
                            );
                        })}
                    </div>

                    {renderView()}
                </>
            )}

            {!meta && !metaError && (
                <p style={{ color: "var(--text-muted)" }}>
                    Initializing Data Inspector…
                </p>
            )}
        </section>
    );
}

export default Database;
