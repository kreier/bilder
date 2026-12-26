import { useEffect, useState } from "react";

import {
    getInspectorScanRootDetail,
    getInspectorScanRoots,
    type InspectorDataset,
    type ScanRootDetailResponse,
    type ScanRootsListResponse,
} from "../../api/inspector";
import {
    BackBar,
    cardStyle,
    EmptyState,
    EntityLink,
    ErrorBanner,
    formatDuration,
    formatTimestamp,
    HashChip,
    JsonBlock,
    monoStyle,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
    type NavigateInspectorFn,
} from "./shared";

interface ScanRootsViewProps {
    dataset: InspectorDataset;
    selectedId?: number;
    onNavigate: NavigateInspectorFn;
}

export function ScanRootsView({
    dataset,
    selectedId,
    onNavigate,
}: ScanRootsViewProps) {
    if (selectedId !== undefined) {
        return (
            <ScanRootDetail
                dataset={dataset}
                rootId={selectedId}
                onNavigate={onNavigate}
            />
        );
    }

    return <ScanRootList dataset={dataset} onNavigate={onNavigate} />;
}

function ScanRootList({
    dataset,
    onNavigate,
}: {
    dataset: InspectorDataset;
    onNavigate: NavigateInspectorFn;
}) {
    const [data, setData] = useState<ScanRootsListResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorScanRoots(dataset)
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
                            : "Could not load scan roots.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset]);

    if (error) {
        return <ErrorBanner message={error} />;
    }

    if (!data) {
        return <p style={{ color: "var(--text-muted)" }}>Loading scan roots…</p>;
    }

    if (data.scan_roots.length === 0) {
        return <EmptyState message="No ScanRoots configured in this catalogue." />;
    }

    return (
        <div style={tableCardStyle}>
            <table style={tableStyle}>
                <thead>
                    <tr>
                        <th style={thStyle}>Root</th>
                        <th style={thStyle}>Status</th>
                        <th style={thStyle}>Canonical Path</th>
                        <th style={thStyle}>Files</th>
                        <th style={thStyle}>Findings</th>
                        <th style={thStyle}>Latest Run</th>
                    </tr>
                </thead>
                <tbody>
                    {data.scan_roots.map((root) => (
                        <tr key={root.id} className="bilder-table-row">
                            <td style={tdStyle}>
                                <div
                                    style={{
                                        display: "flex",
                                        flexDirection: "column",
                                        gap: "4px",
                                    }}
                                >
                                    <EntityLink
                                        label={
                                            root.label
                                                ? `#${root.id} ${root.label}`
                                                : `Root #${root.id}`
                                        }
                                        onClick={() =>
                                            onNavigate("scan-roots", root.id)
                                        }
                                    />
                                </div>
                            </td>
                            <td style={tdStyle}>
                                <StatusBadge
                                    value={root.is_active ? "active" : "retired"}
                                    label={root.is_active ? "Active" : "Retired"}
                                />
                            </td>
                            <td
                                style={{
                                    ...tdStyle,
                                    ...monoStyle,
                                    overflowWrap: "anywhere",
                                }}
                            >
                                {root.path}
                            </td>
                            <td style={tdStyle}>
                                <EntityLink
                                    label={`${root.file_count} (${root.present_file_count} present)`}
                                    tone="slate"
                                    onClick={() =>
                                        onNavigate("files", undefined, {
                                            scan_root_id: String(root.id),
                                        })
                                    }
                                />
                            </td>
                            <td style={tdStyle}>{root.finding_count}</td>
                            <td style={tdStyle}>
                                {root.latest_run ? (
                                    <div
                                        style={{
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "6px",
                                            flexWrap: "wrap",
                                        }}
                                    >
                                        <EntityLink
                                            label={`Run #${root.latest_run.id}`}
                                            tone="slate"
                                            onClick={() =>
                                                onNavigate(
                                                    "scan-runs",
                                                    root.latest_run!.id,
                                                )
                                            }
                                        />
                                        <StatusBadge
                                            value={root.latest_run.status}
                                        />
                                    </div>
                                ) : (
                                    <span style={{ color: "#94a3b8" }}>
                                        Never scanned
                                    </span>
                                )}
                            </td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

function ScanRootDetail({
    dataset,
    rootId,
    onNavigate,
}: {
    dataset: InspectorDataset;
    rootId: number;
    onNavigate: NavigateInspectorFn;
}) {
    const [data, setData] = useState<ScanRootDetailResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorScanRootDetail(rootId, dataset)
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
                            : `Could not load ScanRoot #${rootId}.`,
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, rootId]);

    if (error) {
        return (
            <div>
                <BackBar
                    label="Back to Scan Roots"
                    onBack={() => onNavigate("scan-roots")}
                />
                <ErrorBanner message={error} />
            </div>
        );
    }

    if (!data) {
        return <p style={{ color: "var(--text-muted)" }}>Loading ScanRoot #{rootId}…</p>;
    }

    const { scan_root, counts, scan_runs } = data;

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
            <BackBar
                label="Back to Scan Roots"
                onBack={() => onNavigate("scan-roots")}
                right={
                    <StatusBadge
                        value={scan_root.is_active ? "active" : "retired"}
                        label={scan_root.is_active ? "Active" : "Retired"}
                    />
                }
            />

            <section style={cardStyle}>
                <h2 style={{ margin: "0 0 14px", fontSize: "20px" }}>
                    ScanRoot #{scan_root.id}
                    {scan_root.label ? ` — ${scan_root.label}` : ""}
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
                    <dt style={{ color: "var(--text-muted)" }}>Path</dt>
                    <dd style={{ margin: 0, ...monoStyle, overflowWrap: "anywhere" }}>
                        {scan_root.path}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Tracked Files</dt>
                    <dd
                        style={{
                            margin: 0,
                            display: "flex",
                            alignItems: "center",
                            gap: "8px",
                        }}
                    >
                        <span>
                            {counts.files.total} total ({counts.files.present} present,{" "}
                            {counts.files.missing} missing, {counts.files.excluded}{" "}
                            excluded)
                        </span>
                        <EntityLink
                            label="Browse Files →"
                            tone="slate"
                            onClick={() =>
                                onNavigate("files", undefined, {
                                    scan_root_id: String(scan_root.id),
                                })
                            }
                        />
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Findings</dt>
                    <dd style={{ margin: 0 }}>
                        {counts.findings.total} total ({counts.findings.current}{" "}
                        current, {counts.findings.classified} classified)
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Config Hash</dt>
                    <dd style={{ margin: 0 }}>
                        {scan_root.config_hash ? (
                            <HashChip
                                sha256={scan_root.config_hash}
                                onClick={() => onNavigate("configuration")}
                            />
                        ) : (
                            "—"
                        )}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Created</dt>
                    <dd style={{ margin: 0 }}>
                        {formatTimestamp(scan_root.created_at)}
                    </dd>
                </dl>
            </section>

            <section style={cardStyle}>
                <h3 style={{ margin: "0 0 10px", fontSize: "15.5px" }}>
                    Root Reproducibility Configuration
                </h3>
                <JsonBlock
                    data={scan_root.config}
                    emptyLabel="No root configuration stored."
                />
            </section>

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    ScanRun History ({scan_runs.length})
                </h3>
                {scan_runs.length === 0 ? (
                    <EmptyState message="No ScanRuns have executed against this ScanRoot." />
                ) : (
                    <div style={tableCardStyle}>
                        <table style={tableStyle}>
                            <thead>
                                <tr>
                                    <th style={thStyle}>Run</th>
                                    <th style={thStyle}>Status</th>
                                    <th style={thStyle}>Started</th>
                                    <th style={thStyle}>Duration</th>
                                    <th style={thStyle}>Scanner</th>
                                    <th style={thStyle}>Events</th>
                                </tr>
                            </thead>
                            <tbody>
                                {scan_runs.map((run) => (
                                    <tr key={run.id}>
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
                                            {formatTimestamp(run.started_at)}
                                        </td>
                                        <td style={tdStyle}>
                                            {formatDuration(run.duration_seconds)}
                                        </td>
                                        <td style={{ ...tdStyle, ...monoStyle }}>
                                            {run.scanner_version}
                                        </td>
                                        <td style={tdStyle}>{run.event_count}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>
        </div>
    );
}
