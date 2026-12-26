import type { CSSProperties, ReactNode } from "react";

import type { InspectorEvent } from "../../api/inspector";

export type InspectorTab =
    | "dashboard"
    | "photos"
    | "files"
    | "file-versions"
    | "findings"
    | "scan-roots"
    | "scan-runs"
    | "events"
    | "configuration";

export interface InspectorRoute {
    tab: InspectorTab;
    id?: number;
    params?: Record<string, string>;
}

export type NavigateInspectorFn = (
    tab: InspectorTab,
    id?: number,
    params?: Record<string, string>,
) => void;

export const cardStyle: CSSProperties = {
    background: "var(--bg-surface)",
    border: "1px solid var(--border)",
    borderRadius: "10px",
    padding: "20px",
    color: "var(--text-primary)",
};

export const tableCardStyle: CSSProperties = {
    background: "var(--bg-surface)",
    border: "1px solid var(--border)",
    borderRadius: "10px",
    overflowX: "auto",
    color: "var(--text-primary)",
};

export const tableStyle: CSSProperties = {
    width: "100%",
    borderCollapse: "collapse",
    fontSize: "13.5px",
    color: "var(--text-primary)",
};

export const thStyle: CSSProperties = {
    padding: "11px 14px",
    textAlign: "left",
    color: "var(--text-muted)",
    fontSize: "11.5px",
    fontWeight: 700,
    textTransform: "uppercase",
    letterSpacing: "0.05em",
    borderBottom: "1px solid var(--border)",
    whiteSpace: "nowrap",
};

export const tdStyle: CSSProperties = {
    padding: "11px 14px",
    borderBottom: "1px solid var(--border-subtle)",
    verticalAlign: "top",
    color: "var(--text-primary)",
};

export const monoStyle: CSSProperties = {
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, monospace",
    fontSize: "12.5px",
};

export const inputStyle: CSSProperties = {
    padding: "8px 12px",
    borderRadius: "7px",
    border: "1px solid var(--border-strong)",
    background: "var(--bg-input)",
    color: "var(--text-primary)",
    fontSize: "13.5px",
};

export const buttonStyle: CSSProperties = {
    padding: "7px 13px",
    borderRadius: "7px",
    border: "1px solid var(--border-strong)",
    background: "var(--bg-surface)",
    color: "var(--text-primary)",
    fontSize: "13px",
    fontWeight: 600,
    cursor: "pointer",
};

export function formatBytes(bytes: number | null | undefined): string {
    if (bytes === null || bytes === undefined) {
        return "—";
    }
    if (bytes === 0) {
        return "0 B";
    }
    const units = ["B", "KB", "MB", "GB", "TB"];
    let value = bytes;
    let idx = 0;
    while (value >= 1024 && idx < units.length - 1) {
        value /= 1024;
        idx += 1;
    }
    return `${value >= 100 || idx === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[idx]}`;
}

export function formatBytesDelta(delta: number | null | undefined): string | null {
    if (delta === null || delta === undefined || delta === 0) {
        return null;
    }
    const sign = delta > 0 ? "+" : "-";
    return `${sign}${formatBytes(Math.abs(delta))}`;
}

export function formatDuration(seconds: number | null | undefined): string {
    if (seconds === null || seconds === undefined) {
        return "—";
    }
    if (seconds < 1) {
        return `${Math.round(seconds * 1000)} ms`;
    }
    if (seconds < 60) {
        return `${seconds.toFixed(1)} s`;
    }
    const mins = Math.floor(seconds / 60);
    const secs = Math.round(seconds % 60);
    return `${mins}m ${secs}s`;
}

export function formatTimestamp(ts: string | null | undefined): string {
    if (!ts) {
        return "—";
    }
    return ts.replace("T", " ").replace("+00:00", " UTC");
}

export function shortHash(sha256: string | null | undefined, length = 12): string {
    if (!sha256) {
        return "—";
    }
    return sha256.length > length ? `${sha256.slice(0, length)}…` : sha256;
}

const BADGE_PALETTES: Record<string, { bg: string; fg: string; border: string }> = {
    active: { bg: "var(--ok-bg)", fg: "var(--ok-fg)", border: "var(--ok-border)" },
    present: { bg: "var(--ok-bg)", fg: "var(--ok-fg)", border: "var(--ok-border)" },
    completed: { bg: "var(--ok-bg)", fg: "var(--ok-fg)", border: "var(--ok-border)" },
    classified: { bg: "var(--accent-soft)", fg: "var(--link)", border: "var(--accent-border)" },
    running: { bg: "var(--accent-soft)", fg: "var(--link)", border: "var(--accent-border)" },
    current: { bg: "var(--warn-bg)", fg: "var(--warn-fg)", border: "var(--warn-border)" },
    partial: { bg: "var(--warn-bg)", fg: "var(--warn-fg)", border: "var(--warn-border)" },
    quarantined: { bg: "var(--warn-bg)", fg: "var(--warn-fg)", border: "var(--warn-border)" },
    cancelled: { bg: "var(--bg-muted)", fg: "var(--text-secondary)", border: "var(--border-strong)" },
    excluded: { bg: "var(--bg-muted)", fg: "var(--text-secondary)", border: "var(--border-strong)" },
    retired: { bg: "var(--bg-muted)", fg: "var(--text-secondary)", border: "var(--border-strong)" },
    missing: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    failed: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    error: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    root_unavailable: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    hash_conflict: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    file_missing: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    photo_missing: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    file_modified: { bg: "var(--warn-bg)", fg: "var(--warn-fg)", border: "var(--warn-border)" },
    file_moved: { bg: "var(--purple-bg)", fg: "var(--purple-fg)", border: "var(--purple-border)" },
    finding_classified: { bg: "var(--accent-soft)", fg: "var(--link)", border: "var(--accent-border)" },
    finding_discovered: { bg: "var(--warn-bg)", fg: "var(--warn-fg)", border: "var(--warn-border)" },
    file_discovered: { bg: "var(--ok-bg)", fg: "var(--ok-fg)", border: "var(--ok-border)" },
    version_created: { bg: "var(--sky-bg)", fg: "var(--sky-fg)", border: "var(--sky-border)" },
    manual: { bg: "var(--accent-soft)", fg: "var(--link)", border: "var(--accent-border)" },
    xmp: { bg: "var(--purple-bg)", fg: "var(--purple-fg)", border: "var(--purple-border)" },
    exif: { bg: "var(--ok-bg)", fg: "var(--ok-fg)", border: "var(--ok-border)" },
    external: { bg: "var(--sky-bg)", fg: "var(--sky-fg)", border: "var(--sky-border)" },
    filesystem: { bg: "var(--bg-muted)", fg: "var(--text-secondary)", border: "var(--border-strong)" },
    inferred: { bg: "var(--warn-bg)", fg: "var(--warn-fg)", border: "var(--warn-border)" },
};

export function StatusBadge({
    value,
    label,
}: {
    value: string;
    label?: string;
}) {
    const palette = BADGE_PALETTES[value] ?? {
        bg: "var(--bg-muted)",
        fg: "var(--text-secondary)",
        border: "var(--border-strong)",
    };

    return (
        <span
            style={{
                display: "inline-flex",
                alignItems: "center",
                padding: "2px 8px",
                borderRadius: "999px",
                fontSize: "11.5px",
                fontWeight: 600,
                background: palette.bg,
                color: palette.fg,
                border: `1px solid ${palette.border}`,
                whiteSpace: "nowrap",
            }}
        >
            {label ?? value}
        </span>
    );
}

export function EntityLink({
    label,
    onClick,
    tone = "blue",
}: {
    label: string;
    onClick: () => void;
    tone?: "blue" | "slate" | "purple" | "amber" | "red";
}) {
    const tones = {
        blue: { bg: "var(--accent-soft)", fg: "var(--link)", border: "var(--accent-border)" },
        slate: { bg: "var(--bg-subtle)", fg: "var(--text-secondary)", border: "var(--border-strong)" },
        purple: { bg: "var(--purple-bg)", fg: "var(--purple-fg)", border: "var(--purple-border)" },
        amber: { bg: "var(--warn-bg)", fg: "var(--warn-fg)", border: "var(--warn-border)" },
        red: { bg: "var(--err-bg)", fg: "var(--err-fg)", border: "var(--err-border)" },
    }[tone];

    return (
        <button
            type="button"
            className="bilder-entity-pill"
            onClick={onClick}
            style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "4px",
                padding: "2px 8px",
                borderRadius: "6px",
                border: `1px solid ${tones.border}`,
                background: tones.bg,
                color: tones.fg,
                fontSize: "12px",
                fontWeight: 600,
                fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                cursor: "pointer",
                whiteSpace: "nowrap",
            }}
        >
            {label}
        </button>
    );
}

export function HashChip({
    sha256,
    onClick,
    full = false,
}: {
    sha256: string;
    onClick?: () => void;
    full?: boolean;
}) {
    const display = full ? sha256 : shortHash(sha256, 12);
    if (onClick) {
        return (
            <button
                type="button"
                className="bilder-entity-pill"
                title={sha256}
                onClick={onClick}
                style={{
                    ...monoStyle,
                    padding: "2px 7px",
                    borderRadius: "6px",
                    border: "1px solid var(--border-strong)",
                    background: "var(--bg-subtle)",
                    color: "var(--text-primary)",
                    cursor: "pointer",
                    wordBreak: full ? "break-all" : undefined,
                    textAlign: "left",
                }}
            >
                {display}
            </button>
        );
    }

    return (
        <code
            title={sha256}
            style={{
                ...monoStyle,
                padding: "2px 6px",
                borderRadius: "5px",
                background: "var(--bg-code)",
                color: "var(--text-primary)",
                wordBreak: full ? "break-all" : undefined,
            }}
        >
            {display}
        </code>
    );
}

export function BackBar({
    label,
    onBack,
    right,
}: {
    label: string;
    onBack: () => void;
    right?: ReactNode;
}) {
    return (
        <div
            style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "12px",
                marginBottom: "16px",
                flexWrap: "wrap",
            }}
        >
            <button type="button" onClick={onBack} style={buttonStyle}>
                ← {label}
            </button>
            {right}
        </div>
    );
}

export function ErrorBanner({ message }: { message: string }) {
    return (
        <div
            style={{
                padding: "14px 16px",
                borderRadius: "8px",
                background: "var(--err-bg)",
                border: "1px solid var(--err-border)",
                color: "var(--err-fg)",
                fontSize: "14px",
                marginBottom: "16px",
            }}
        >
            {message}
        </div>
    );
}

export function EmptyState({ message }: { message: string }) {
    return (
        <div
            style={{
                ...cardStyle,
                borderStyle: "dashed",
                color: "var(--text-muted)",
                fontSize: "14px",
                textAlign: "center",
                padding: "28px",
            }}
        >
            {message}
        </div>
    );
}

export function JsonBlock({
    data,
    emptyLabel = "None",
}: {
    data: unknown;
    emptyLabel?: string;
}) {
    if (data === null || data === undefined) {
        return <span style={{ color: "var(--text-faint)", fontSize: "13px" }}>{emptyLabel}</span>;
    }
    const text =
        typeof data === "string" ? data : JSON.stringify(data, null, 2);
    return (
        <pre
            style={{
                ...monoStyle,
                margin: 0,
                padding: "12px 14px",
                borderRadius: "8px",
                background: "var(--bg-subtle)",
                border: "1px solid var(--border)",
                color: "var(--text-primary)",
                overflowX: "auto",
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
                fontSize: "12px",
                lineHeight: 1.5,
            }}
        >
            {text}
        </pre>
    );
}

export function EventEntityChip({
    entityType,
    entityId,
    onNavigate,
}: {
    entityType: string | null;
    entityId: number | null;
    onNavigate: NavigateInspectorFn;
}) {
    if (!entityType || entityId === null) {
        return <span style={{ color: "#94a3b8" }}>—</span>;
    }

    switch (entityType) {
        case "photo":
            return (
                <EntityLink
                    label={`Photo #${entityId}`}
                    onClick={() => onNavigate("photos", entityId)}
                />
            );
        case "file":
            return (
                <EntityLink
                    label={`File #${entityId}`}
                    tone="slate"
                    onClick={() => onNavigate("files", entityId)}
                />
            );
        case "file_version":
            return (
                <EntityLink
                    label={`Version #${entityId}`}
                    tone="purple"
                    onClick={() => onNavigate("file-versions", entityId)}
                />
            );
        case "finding":
            return (
                <EntityLink
                    label={`Finding #${entityId}`}
                    tone="amber"
                    onClick={() => onNavigate("findings", entityId)}
                />
            );
        case "scan_root":
            return (
                <EntityLink
                    label={`Root #${entityId}`}
                    tone="slate"
                    onClick={() => onNavigate("scan-roots", entityId)}
                />
            );
        default:
            return (
                <code style={monoStyle}>
                    {entityType} #{entityId}
                </code>
            );
    }
}

export function EventTable({
    events,
    onNavigate,
    showRunColumn = true,
}: {
    events: InspectorEvent[];
    onNavigate: NavigateInspectorFn;
    showRunColumn?: boolean;
}) {
    if (events.length === 0) {
        return <EmptyState message="No audit events recorded for this selection." />;
    }

    return (
        <div style={tableCardStyle}>
            <table style={tableStyle}>
                <thead>
                    <tr>
                        <th style={thStyle}>Event</th>
                        <th style={thStyle}>Entity</th>
                        {showRunColumn && <th style={thStyle}>ScanRun</th>}
                        <th style={thStyle}>Path / Details</th>
                        <th style={thStyle}>Occurred</th>
                    </tr>
                </thead>
                <tbody>
                    {events.map((ev) => {
                        const detailsObj =
                            ev.details && typeof ev.details === "object"
                                ? ev.details
                                : null;
                        const oldPath =
                            detailsObj && typeof detailsObj.old_path === "string"
                                ? detailsObj.old_path
                                : null;
                        const newPath =
                            detailsObj && typeof detailsObj.new_path === "string"
                                ? detailsObj.new_path
                                : null;

                        return (
                            <tr key={ev.id}>
                                <td style={tdStyle}>
                                    <div
                                        style={{
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "6px",
                                        }}
                                    >
                                        <span
                                            style={{
                                                ...monoStyle,
                                                color: "#94a3b8",
                                                fontSize: "11.5px",
                                            }}
                                        >
                                            #{ev.id}
                                        </span>
                                        <StatusBadge value={ev.event_type} />
                                    </div>
                                </td>
                                <td style={tdStyle}>
                                    <EventEntityChip
                                        entityType={ev.entity_type}
                                        entityId={ev.entity_id}
                                        onNavigate={onNavigate}
                                    />
                                </td>
                                {showRunColumn && (
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Run #${ev.scan_run_id}`}
                                            tone="slate"
                                            onClick={() =>
                                                onNavigate("scan-runs", ev.scan_run_id)
                                            }
                                        />
                                    </td>
                                )}
                                <td style={tdStyle}>
                                    {oldPath && newPath ? (
                                        <div style={{ ...monoStyle, marginBottom: "4px" }}>
                                            <span style={{ color: "#94a3b8" }}>
                                                {oldPath}
                                            </span>{" "}
                                            → <strong>{newPath}</strong>
                                        </div>
                                    ) : ev.rel_path ? (
                                        <div
                                            style={{
                                                ...monoStyle,
                                                overflowWrap: "anywhere",
                                                marginBottom: detailsObj ? "4px" : 0,
                                            }}
                                        >
                                            {ev.rel_path}
                                        </div>
                                    ) : null}
                                    {ev.details !== null && (
                                        <div
                                            style={{
                                                ...monoStyle,
                                                fontSize: "11.5px",
                                                color: "var(--text-secondary)",
                                                overflowWrap: "anywhere",
                                            }}
                                        >
                                            {typeof ev.details === "string"
                                                ? ev.details
                                                : JSON.stringify(ev.details)}
                                        </div>
                                    )}
                                </td>
                                <td
                                    style={{
                                        ...tdStyle,
                                        whiteSpace: "nowrap",
                                        color: "#64748b",
                                        fontSize: "12.5px",
                                    }}
                                >
                                    {formatTimestamp(ev.occurred_at)}
                                </td>
                            </tr>
                        );
                    })}
                </tbody>
            </table>
        </div>
    );
}
