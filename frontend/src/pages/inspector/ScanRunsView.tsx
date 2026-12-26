import { useEffect, useState } from "react";

import {
    getInspectorScanRoots,
    getInspectorScanRunDetail,
    getInspectorScanRuns,
    type InspectorDataset,
    type ScanRootSummary,
    type ScanRunDetailResponse,
    type ScanRunsListResponse,
} from "../../api/inspector";
import {
    BackBar,
    cardStyle,
    EmptyState,
    EntityLink,
    ErrorBanner,
    EventTable,
    formatDuration,
    formatTimestamp,
    HashChip,
    inputStyle,
    JsonBlock,
    monoStyle,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
    type NavigateInspectorFn,
} from "./shared";

interface ScanRunsViewProps {
    dataset: InspectorDataset;
    selectedId?: number;
    initialStatus?: string;
    onNavigate: NavigateInspectorFn;
}

export function ScanRunsView({
    dataset,
    selectedId,
    initialStatus = "",
    onNavigate,
}: ScanRunsViewProps) {
    if (selectedId !== undefined) {
        return (
            <ScanRunDetail
                dataset={dataset}
                runId={selectedId}
                onNavigate={onNavigate}
            />
        );
    }

    return (
        <ScanRunList
            dataset={dataset}
            initialStatus={initialStatus}
            onNavigate={onNavigate}
        />
    );
}

function ScanRunList({
    dataset,
    initialStatus,
    onNavigate,
}: {
    dataset: InspectorDataset;
    initialStatus: string;
    onNavigate: NavigateInspectorFn;
}) {
    const [status, setStatus] = useState(initialStatus);
    const [rootId, setRootId] = useState("");
    const [roots, setRoots] = useState<ScanRootSummary[]>([]);
    const [data, setData] = useState<ScanRunsListResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorScanRoots(dataset)
            .then((res) => {
                if (active) {
                    setRoots(res.scan_roots);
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
        getInspectorScanRuns({
            dataset,
            status: status || undefined,
            scan_root_id: rootId ? Number(rootId) : undefined,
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
                            : "Could not load scan runs.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, status, rootId]);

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
                    aria-label="Filter by run status"
                    value={status}
                    onChange={(e) => setStatus(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All statuses</option>
                    <option value="completed">completed</option>
                    <option value="failed">failed</option>
                    <option value="running">running</option>
                    <option value="cancelled">cancelled</option>
                    <option value="partial">partial</option>
                </select>

                <select
                    aria-label="Filter by scan root"
                    value={rootId}
                    onChange={(e) => setRootId(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All scan roots</option>
                    {roots.map((r) => (
                        <option key={r.id} value={String(r.id)}>
                            {r.label ?? r.path}
                        </option>
                    ))}
                </select>

                {data && (
                    <span style={{ fontSize: "13px", color: "var(--text-muted)" }}>
                        {data.total.toLocaleString()} scan run(s)
                    </span>
                )}
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && (
                <p style={{ color: "var(--text-muted)" }}>Loading scan runs…</p>
            )}
            {!error && data && data.scan_runs.length === 0 && (
                <EmptyState message="No ScanRuns match the current filter." />
            )}

            {!error && data && data.scan_runs.length > 0 && (
                <div style={tableCardStyle}>
                    <table style={tableStyle}>
                        <thead>
                            <tr>
                                <th style={thStyle}>Run</th>
                                <th style={thStyle}>Status</th>
                                <th style={thStyle}>Scan Root</th>
                                <th style={thStyle}>Started</th>
                                <th style={thStyle}>Duration</th>
                                <th style={thStyle}>Config Hash</th>
                                <th style={thStyle}>Events</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.scan_runs.map((run) => (
                                <tr key={run.id} className="bilder-table-row">
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Run #${run.id}`}
                                            onClick={() =>
                                                onNavigate("scan-runs", run.id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <StatusBadge value={run.status} />
                                    </td>
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={
                                                run.scan_root_label ??
                                                `Root #${run.scan_root_id}`
                                            }
                                            tone="slate"
                                            onClick={() =>
                                                onNavigate(
                                                    "scan-roots",
                                                    run.scan_root_id,
                                                )
                                            }
                                        />
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            fontSize: "12.5px",
                                            whiteSpace: "nowrap",
                                        }}
                                    >
                                        {formatTimestamp(run.started_at)}
                                    </td>
                                    <td style={tdStyle}>
                                        {formatDuration(run.duration_seconds)}
                                    </td>
                                    <td style={tdStyle}>
                                        <HashChip
                                            sha256={run.config_hash}
                                            onClick={() =>
                                                onNavigate("configuration")
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <span>{run.event_count}</span>
                                        {run.issue_event_count > 0 && (
                                            <span style={{ marginLeft: "6px" }}>
                                                <StatusBadge
                                                    value="error"
                                                    label={`${run.issue_event_count} issue${run.issue_event_count > 1 ? "s" : ""}`}
                                                />
                                            </span>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}

function ScanRunDetail({
    dataset,
    runId,
    onNavigate,
}: {
    dataset: InspectorDataset;
    runId: number;
    onNavigate: NavigateInspectorFn;
}) {
    const [data, setData] = useState<ScanRunDetailResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorScanRunDetail(runId, dataset)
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
                            : `Could not load ScanRun #${runId}.`,
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, runId]);

    if (error) {
        return (
            <div>
                <BackBar
                    label="Back to Scan Runs"
                    onBack={() => onNavigate("scan-runs")}
                />
                <ErrorBanner message={error} />
            </div>
        );
    }

    if (!data) {
        return <p style={{ color: "var(--text-muted)" }}>Loading ScanRun #{runId}…</p>;
    }

    const { scan_run, event_counts_by_type, findings, events } = data;

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
            <BackBar
                label="Back to Scan Runs"
                onBack={() => onNavigate("scan-runs")}
                right={<StatusBadge value={scan_run.status} />}
            />

            <section style={cardStyle}>
                <h2 style={{ margin: "0 0 14px", fontSize: "20px" }}>
                    ScanRun #{scan_run.id}
                </h2>
                <dl
                    style={{
                        display: "grid",
                        gridTemplateColumns: "max-content 1fr",
                        gap: "8px 20px",
                        margin: 0,
                        fontSize: "13.5px",
                    }}
                >
                    <dt style={{ color: "var(--text-muted)" }}>Scan Root</dt>
                    <dd
                        style={{
                            margin: 0,
                            display: "flex",
                            alignItems: "center",
                            gap: "8px",
                            flexWrap: "wrap",
                        }}
                    >
                        <EntityLink
                            label={
                                scan_run.scan_root_label ??
                                `Root #${scan_run.scan_root_id}`
                            }
                            tone="slate"
                            onClick={() =>
                                onNavigate("scan-roots", scan_run.scan_root_id)
                            }
                        />
                        <code style={{ ...monoStyle, color: "var(--text-muted)" }}>
                            {scan_run.scan_root_path}
                        </code>
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Scanner Version</dt>
                    <dd style={{ margin: 0, ...monoStyle }}>
                        {scan_run.scanner_version}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Started</dt>
                    <dd style={{ margin: 0 }}>
                        {formatTimestamp(scan_run.started_at)}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Completed</dt>
                    <dd style={{ margin: 0 }}>
                        {formatTimestamp(scan_run.completed_at)}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Duration</dt>
                    <dd style={{ margin: 0 }}>
                        {formatDuration(scan_run.duration_seconds)}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Config Hash</dt>
                    <dd style={{ margin: 0 }}>
                        <HashChip
                            sha256={scan_run.config_hash}
                            full
                            onClick={() => onNavigate("configuration")}
                        />
                    </dd>
                </dl>

                {scan_run.summary && (
                    <div style={{ marginTop: "16px" }}>
                        <div
                            style={{
                                fontSize: "12px",
                                fontWeight: 700,
                                textTransform: "uppercase",
                                letterSpacing: "0.05em",
                                color: "var(--text-muted)",
                                marginBottom: "8px",
                            }}
                        >
                            Run Summary Counts
                        </div>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                            {Object.entries(scan_run.summary).map(([key, val]) => (
                                <span
                                    key={key}
                                    style={{
                                        padding: "5px 10px",
                                        borderRadius: "7px",
                                        background: "var(--bg-subtle)",
                                        border: "1px solid var(--border)",
                                        fontSize: "13px",
                                    }}
                                >
                                    <span style={{ color: "var(--text-muted)" }}>{key}: </span>
                                    <strong>{String(val)}</strong>
                                </span>
                            ))}
                        </div>
                    </div>
                )}

                {Object.keys(event_counts_by_type).length > 0 && (
                    <div style={{ marginTop: "16px" }}>
                        <div
                            style={{
                                fontSize: "12px",
                                fontWeight: 700,
                                textTransform: "uppercase",
                                letterSpacing: "0.05em",
                                color: "var(--text-muted)",
                                marginBottom: "8px",
                            }}
                        >
                            Events By Type
                        </div>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                            {Object.entries(event_counts_by_type).map(
                                ([evType, count]) => (
                                    <StatusBadge
                                        key={evType}
                                        value={evType}
                                        label={`${evType}: ${count}`}
                                    />
                                ),
                            )}
                        </div>
                    </div>
                )}
            </section>

            <section style={cardStyle}>
                <h3 style={{ margin: "0 0 10px", fontSize: "15.5px" }}>
                    Effective Configuration Snapshot
                </h3>
                <JsonBlock data={scan_run.config_snapshot} />
            </section>

            {findings.length > 0 && (
                <section style={cardStyle}>
                    <h3 style={{ margin: "0 0 10px", fontSize: "15.5px" }}>
                        Findings Discovered in Run #{scan_run.id} ({findings.length})
                    </h3>
                    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                        {findings.map((fn) => (
                            <div
                                key={fn.id}
                                style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: "10px",
                                    flexWrap: "wrap",
                                    fontSize: "13px",
                                }}
                            >
                                <EntityLink
                                    label={`Finding #${fn.id}`}
                                    tone="amber"
                                    onClick={() => onNavigate("findings", fn.id)}
                                />
                                <StatusBadge value={fn.state} />
                                <code style={monoStyle}>{fn.rel_path}</code>
                                {fn.classification && (
                                    <span style={{ color: "var(--text-muted)" }}>
                                        ({fn.classification})
                                    </span>
                                )}
                            </div>
                        ))}
                    </div>
                </section>
            )}

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Audit Events ({events.length})
                </h3>
                <EventTable
                    events={events}
                    onNavigate={onNavigate}
                    showRunColumn={false}
                />
            </section>
        </div>
    );
}
