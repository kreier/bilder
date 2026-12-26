import { useEffect, useState } from "react";

import {
    getInspectorEvents,
    getInspectorScanRoots,
    getInspectorScanRuns,
    type EventsListResponse,
    type InspectorDataset,
    type ScanRootSummary,
    type ScanRunSummary,
} from "../../api/inspector";
import {
    buttonStyle,
    ErrorBanner,
    EventTable,
    inputStyle,
    type NavigateInspectorFn,
} from "./shared";

interface EventsViewProps {
    dataset: InspectorDataset;
    initialEventType?: string;
    initialScanRunId?: string;
    onNavigate: NavigateInspectorFn;
}

export function EventsView({
    dataset,
    initialEventType = "",
    initialScanRunId = "",
    onNavigate,
}: EventsViewProps) {
    const [scanRunId, setScanRunId] = useState(initialScanRunId);
    const [scanRootId, setScanRootId] = useState("");
    const [eventType, setEventType] = useState(initialEventType);
    const [entityType, setEntityType] = useState("");
    const [search, setSearch] = useState("");

    const [roots, setRoots] = useState<ScanRootSummary[]>([]);
    const [runs, setRuns] = useState<ScanRunSummary[]>([]);
    const [data, setData] = useState<EventsListResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        Promise.all([
            getInspectorScanRoots(dataset),
            getInspectorScanRuns({ dataset, limit: 100 }),
        ])
            .then(([rootsRes, runsRes]) => {
                if (active) {
                    setRoots(rootsRes.scan_roots);
                    setRuns(runsRes.scan_runs);
                }
            })
            .catch(() => {
                // Non-fatal
            });
        return () => {
            active = false;
        };
    }, [dataset]);

    useEffect(() => {
        let active = true;
        getInspectorEvents({
            dataset,
            scan_run_id: scanRunId ? Number(scanRunId) : undefined,
            scan_root_id: scanRootId ? Number(scanRootId) : undefined,
            event_type: eventType || undefined,
            entity_type: entityType || undefined,
            search: search.trim() || undefined,
            limit: 200,
        })
            .then((res) => {
                if (active) {
                    setError(null);
                    setData(res);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load scan events.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, scanRunId, scanRootId, eventType, entityType, search]);

    const hasFilters = Boolean(
        scanRunId || scanRootId || eventType || entityType || search.trim(),
    );

    const clearFilters = () => {
        setScanRunId("");
        setScanRootId("");
        setEventType("");
        setEntityType("");
        setSearch("");
    };

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
            <div
                style={{
                    display: "flex",
                    gap: "10px",
                    flexWrap: "wrap",
                    alignItems: "center",
                }}
            >
                <select
                    aria-label="Filter by ScanRun"
                    value={scanRunId}
                    onChange={(e) => setScanRunId(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All ScanRuns</option>
                    {runs.map((r) => (
                        <option key={r.id} value={String(r.id)}>
                            Run #{r.id} ({r.status})
                        </option>
                    ))}
                </select>

                <select
                    aria-label="Filter by ScanRoot"
                    value={scanRootId}
                    onChange={(e) => setScanRootId(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All ScanRoots</option>
                    {roots.map((r) => (
                        <option key={r.id} value={String(r.id)}>
                            {r.label ?? r.path}
                        </option>
                    ))}
                </select>

                <select
                    aria-label="Filter by event type"
                    value={eventType}
                    onChange={(e) => setEventType(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All event types</option>
                    {(data?.available_event_types ?? []).map((et) => (
                        <option key={et} value={et}>
                            {et}
                        </option>
                    ))}
                </select>

                <select
                    aria-label="Filter by entity type"
                    value={entityType}
                    onChange={(e) => setEntityType(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All entity types</option>
                    {(data?.available_entity_types ?? []).map((ent) => (
                        <option key={ent} value={ent}>
                            {ent}
                        </option>
                    ))}
                </select>

                <input
                    type="search"
                    placeholder="Search path or details…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    style={{ ...inputStyle, minWidth: "200px", flex: "1 1 200px" }}
                />

                {hasFilters && (
                    <button type="button" onClick={clearFilters} style={buttonStyle}>
                        Clear
                    </button>
                )}

                {data && (
                    <span style={{ fontSize: "13px", color: "var(--text-muted)" }}>
                        {data.total.toLocaleString()} event(s)
                    </span>
                )}
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && (
                <p style={{ color: "var(--text-muted)" }}>Loading audit events…</p>
            )}
            {!error && data && (
                <EventTable events={data.events} onNavigate={onNavigate} />
            )}
        </div>
    );
}
