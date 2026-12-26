import { useEffect, useState } from "react";

import {
    getInspectorDashboard,
    type InspectorDashboard,
    type InspectorDataset,
} from "../../api/inspector";
import {
    cardStyle,
    EntityLink,
    ErrorBanner,
    EventTable,
    formatDuration,
    formatTimestamp,
    HashChip,
    StatusBadge,
    type NavigateInspectorFn,
} from "./shared";

interface DashboardViewProps {
    dataset: InspectorDataset;
    onNavigate: NavigateInspectorFn;
}

export function DashboardView({ dataset, onNavigate }: DashboardViewProps) {
    const [data, setData] = useState<InspectorDashboard | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorDashboard(dataset)
            .then((result) => {
                if (active) {
                    setError(null);
                    setData(result);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load inspector dashboard.",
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
        return <p style={{ color: "var(--text-muted)" }}>Loading catalogue dashboard…</p>;
    }

    const { counts, highlights, latest_scan_run, recent_events } = data;
    const isEmpty =
        counts.photos.total === 0 &&
        counts.files.total === 0 &&
        counts.scan_runs.total === 0 &&
        counts.findings.total === 0;

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "24px" }}>
            {isEmpty && (
                <div
                    style={{
                        ...cardStyle,
                        background: "var(--accent-soft)",
                        borderColor: "var(--accent-border)",
                        color: "var(--link)",
                        fontSize: "14px",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "12px",
                        flexWrap: "wrap",
                    }}
                >
                    <div>
                        <strong>Catalogue is clean and empty.</strong> Open{" "}
                        <a
                            href="#/browse"
                            style={{ color: "var(--link)", fontWeight: 700 }}
                        >
                            Browse
                        </a>{" "}
                        to scan your first photo folder into the catalogue.
                    </div>
                </div>
            )}

            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))",
                    gap: "14px",
                }}
            >
                <MetricTile
                    label="Logical Photos"
                    value={counts.photos.total}
                    sub={`${counts.photos.active} active · ${counts.photos.missing} missing`}
                    onClick={() => onNavigate("photos")}
                />
                <MetricTile
                    label="Physical Files"
                    value={counts.files.total}
                    sub={`${counts.files.present} present · ${counts.files.missing} missing`}
                    onClick={() => onNavigate("files")}
                />
                <MetricTile
                    label="FileVersions"
                    value={counts.file_versions}
                    sub={`${highlights.multi_version_files} edited file(s)`}
                    onClick={() => onNavigate("file-versions")}
                />
                <MetricTile
                    label="Findings"
                    value={counts.findings.total}
                    sub={`${counts.findings.current} unclassified · ${counts.findings.classified} promoted`}
                    onClick={() => onNavigate("findings")}
                />
                <MetricTile
                    label="Scan Roots"
                    value={counts.scan_roots}
                    sub="Configured targets"
                    onClick={() => onNavigate("scan-roots")}
                />
                <MetricTile
                    label="Scan Runs"
                    value={counts.scan_runs.total}
                    sub={`${counts.scan_runs.completed} completed · ${counts.scan_runs.failed} failed`}
                    onClick={() => onNavigate("scan-runs")}
                />
                <MetricTile
                    label="Derivations"
                    value={counts.photo_derivations}
                    sub="Provenance edges"
                    onClick={() => onNavigate("photos")}
                />
                <MetricTile
                    label="Scan Events"
                    value={counts.scan_events}
                    sub="Append-only audit log"
                    onClick={() => onNavigate("events")}
                />
                <MetricTile
                    label="Metadata Obs."
                    value={counts.metadata?.observations ?? 0}
                    sub={`${counts.metadata?.photos_with_metadata ?? 0} photo(s) reconciled`}
                    onClick={() => onNavigate("photos")}
                />
                {data.database_size_bytes !== null &&
                    data.database_size_bytes !== undefined && (
                        <MetricTile
                            label="SQLite DB Size"
                            value={`${Math.round(
                                data.database_size_bytes / 1024,
                            ).toLocaleString()} KB`}
                            sub={
                                data.database_size_bytes >= 1024 * 1024
                                    ? `${(
                                          data.database_size_bytes /
                                          (1024 * 1024)
                                      ).toFixed(2)} MB on disk`
                                    : `${data.database_size_bytes.toLocaleString()} bytes on disk`
                            }
                            onClick={() => onNavigate("configuration")}
                        />
                    )}
            </div>

            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
                    gap: "16px",
                }}
            >
                <section style={cardStyle}>
                    <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                        Catalogue Signals &amp; Validation Checks
                    </h2>
                    <div
                        style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: "10px",
                            fontSize: "13.5px",
                        }}
                    >
                        <SignalRow
                            label="Missing Photos"
                            count={highlights.missing_photos}
                            tone={highlights.missing_photos > 0 ? "red" : "ok"}
                            actionLabel="Inspect"
                            onAction={() =>
                                onNavigate("photos", undefined, { status: "missing" })
                            }
                        />
                        <SignalRow
                            label="Missing Files"
                            count={highlights.missing_files}
                            tone={highlights.missing_files > 0 ? "red" : "ok"}
                            actionLabel="Inspect"
                            onAction={() =>
                                onNavigate("files", undefined, { state: "missing" })
                            }
                        />
                        <SignalRow
                            label="Unclassified Findings"
                            count={highlights.unclassified_findings}
                            tone={
                                highlights.unclassified_findings > 0 ? "amber" : "ok"
                            }
                            actionLabel="Review"
                            onAction={() =>
                                onNavigate("findings", undefined, { state: "current" })
                            }
                        />
                        <SignalRow
                            label="Failed Scan Runs"
                            count={highlights.failed_scan_runs}
                            tone={highlights.failed_scan_runs > 0 ? "red" : "ok"}
                            actionLabel="Inspect"
                            onAction={() =>
                                onNavigate("scan-runs", undefined, { status: "failed" })
                            }
                        />
                        <SignalRow
                            label="Physical Duplicate Hashes (Same Photo)"
                            count={highlights.duplicate_hashes}
                            tone="blue"
                            actionLabel="View Hashes"
                            onAction={() =>
                                onNavigate("file-versions", undefined, {
                                    duplicates_only: "true",
                                })
                            }
                        />
                        <SignalRow
                            label="Hash Conflicts Across Distinct Photos"
                            count={highlights.hash_conflicts}
                            tone={highlights.hash_conflicts > 0 ? "red" : "ok"}
                            actionLabel="Inspect Conflicts"
                            onAction={() =>
                                onNavigate("events", undefined, {
                                    event_type: "hash_conflict",
                                })
                            }
                        />
                        <SignalRow
                            label="Multi-File Photos (Duplicates & RAW+JPEG)"
                            count={highlights.multi_file_photos}
                            tone="blue"
                            actionLabel="Browse Photos"
                            onAction={() => onNavigate("photos")}
                        />
                        <SignalRow
                            label="Photos With GPS Coordinates"
                            count={highlights.photos_with_gps ?? 0}
                            tone="blue"
                            actionLabel="Filter GPS"
                            onAction={() =>
                                onNavigate("photos", undefined, {
                                    has_gps: "true",
                                })
                            }
                        />
                        <SignalRow
                            label="Competing Metadata Observations"
                            count={highlights.metadata_conflicts ?? 0}
                            tone={
                                (highlights.metadata_conflicts ?? 0) > 0
                                    ? "amber"
                                    : "ok"
                            }
                            actionLabel="Inspect"
                            onAction={() =>
                                onNavigate("photos", undefined, {
                                    has_conflicts: "true",
                                })
                            }
                        />
                    </div>
                </section>

                <section style={cardStyle}>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "14px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "16px" }}>
                            Latest Scan Run
                        </h2>
                        {latest_scan_run && (
                            <EntityLink
                                label={`Run #${latest_scan_run.id}`}
                                onClick={() =>
                                    onNavigate("scan-runs", latest_scan_run.id)
                                }
                            />
                        )}
                    </div>

                    {latest_scan_run ? (
                        <dl
                            style={{
                                display: "grid",
                                gridTemplateColumns: "max-content 1fr",
                                gap: "8px 18px",
                                margin: 0,
                                fontSize: "13.5px",
                            }}
                        >
                            <dt style={{ color: "var(--text-muted)" }}>Status</dt>
                            <dd style={{ margin: 0 }}>
                                <StatusBadge value={latest_scan_run.status} />
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Scan Root</dt>
                            <dd style={{ margin: 0 }}>
                                <EntityLink
                                    label={
                                        latest_scan_run.scan_root_label ??
                                        `Root #${latest_scan_run.scan_root_id}`
                                    }
                                    tone="slate"
                                    onClick={() =>
                                        onNavigate(
                                            "scan-roots",
                                            latest_scan_run.scan_root_id,
                                        )
                                    }
                                />
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Started</dt>
                            <dd style={{ margin: 0 }}>
                                {formatTimestamp(latest_scan_run.started_at)}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Duration</dt>
                            <dd style={{ margin: 0 }}>
                                {formatDuration(latest_scan_run.duration_seconds)}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Scanner</dt>
                            <dd style={{ margin: 0 }}>
                                <code>{latest_scan_run.scanner_version}</code>
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Config Hash</dt>
                            <dd style={{ margin: 0 }}>
                                <HashChip
                                    sha256={latest_scan_run.config_hash}
                                    onClick={() => onNavigate("configuration")}
                                />
                            </dd>

                            {latest_scan_run.summary && (
                                <>
                                    <dt style={{ color: "var(--text-muted)" }}>Summary</dt>
                                    <dd
                                        style={{
                                            margin: 0,
                                            display: "flex",
                                            flexWrap: "wrap",
                                            gap: "6px",
                                        }}
                                    >
                                        {Object.entries(latest_scan_run.summary).map(
                                            ([k, v]) => (
                                                <span
                                                    key={k}
                                                    style={{
                                                        padding: "2px 7px",
                                                        borderRadius: "5px",
                                                        background: "var(--bg-muted)",
                                                        fontSize: "12px",
                                                        color: "var(--text-secondary)",
                                                    }}
                                                >
                                                    {k}: <strong>{String(v)}</strong>
                                                </span>
                                            ),
                                        )}
                                    </dd>
                                </>
                            )}
                        </dl>
                    ) : (
                        <p style={{ color: "var(--text-muted)", margin: 0 }}>
                            No scan runs recorded in this catalogue yet.
                        </p>
                    )}
                </section>
            </div>

            <section>
                <div
                    style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        marginBottom: "12px",
                    }}
                >
                    <h2 style={{ margin: 0, fontSize: "17px" }}>
                        Recent Audit Events
                    </h2>
                    <EntityLink
                        label="Open Full Event Stream →"
                        tone="slate"
                        onClick={() => onNavigate("events")}
                    />
                </div>
                <EventTable events={recent_events} onNavigate={onNavigate} />
            </section>
        </div>
    );
}

function MetricTile({
    label,
    value,
    sub,
    onClick,
}: {
    label: string;
    value: number | string;
    sub: string;
    onClick: () => void;
}) {
    return (
        <button
            type="button"
            className="bilder-inspector-tile"
            onClick={onClick}
            style={{
                ...cardStyle,
                textAlign: "left",
                cursor: "pointer",
                padding: "16px 18px",
            }}
        >
            <div style={{ fontSize: "12.5px", color: "var(--text-muted)", fontWeight: 600 }}>
                {label}
            </div>
            <div
                style={{
                    fontSize: "26px",
                    fontWeight: 700,
                    color: "var(--text-primary)",
                    margin: "4px 0",
                }}
            >
                {typeof value === "number" ? value.toLocaleString() : value}
            </div>
            <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>{sub}</div>
        </button>
    );
}

function SignalRow({
    label,
    count,
    tone,
    actionLabel,
    onAction,
}: {
    label: string;
    count: number;
    tone: "ok" | "blue" | "amber" | "red";
    actionLabel: string;
    onAction: () => void;
}) {
    const colors = {
        ok: "#047857",
        blue: "#1d4ed8",
        amber: "#b45309",
        red: "#b91c1c",
    }[tone];

    return (
        <div
            style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "12px",
                paddingBottom: "8px",
                borderBottom: "1px solid var(--border-subtle)",
            }}
        >
            <span style={{ color: "var(--text-secondary)" }}>{label}</span>
            <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                <strong style={{ color: colors, minWidth: "24px", textAlign: "right" }}>
                    {count}
                </strong>
                <EntityLink
                    label={actionLabel}
                    tone={tone === "red" ? "red" : tone === "amber" ? "amber" : "slate"}
                    onClick={onAction}
                />
            </div>
        </div>
    );
}
