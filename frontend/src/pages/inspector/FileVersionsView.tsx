import { useEffect, useState } from "react";

import {
    getInspectorFileVersionDetail,
    getInspectorFileVersions,
    type FileVersionDetailResponse,
    type FileVersionsListResponse,
    type InspectorDataset,
} from "../../api/inspector";
import {
    BackBar,
    cardStyle,
    EmptyState,
    EntityLink,
    ErrorBanner,
    EventTable,
    formatBytes,
    formatTimestamp,
    HashChip,
    inputStyle,
    monoStyle,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
    type NavigateInspectorFn,
} from "./shared";

interface FileVersionsViewProps {
    dataset: InspectorDataset;
    selectedId?: number;
    initialDuplicatesOnly?: boolean;
    onNavigate: NavigateInspectorFn;
}

export function FileVersionsView({
    dataset,
    selectedId,
    initialDuplicatesOnly = false,
    onNavigate,
}: FileVersionsViewProps) {
    if (selectedId !== undefined) {
        return (
            <FileVersionDetail
                dataset={dataset}
                versionId={selectedId}
                onNavigate={onNavigate}
            />
        );
    }

    return (
        <FileVersionList
            dataset={dataset}
            initialDuplicatesOnly={initialDuplicatesOnly}
            onNavigate={onNavigate}
        />
    );
}

function FileVersionList({
    dataset,
    initialDuplicatesOnly,
    onNavigate,
}: {
    dataset: InspectorDataset;
    initialDuplicatesOnly: boolean;
    onNavigate: NavigateInspectorFn;
}) {
    const [search, setSearch] = useState("");
    const [duplicatesOnly, setDuplicatesOnly] = useState(initialDuplicatesOnly);
    const [data, setData] = useState<FileVersionsListResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorFileVersions({
            dataset,
            search: search.trim() || undefined,
            duplicates_only: duplicatesOnly,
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
                            : "Could not load file versions.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, search, duplicatesOnly]);

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
            <div
                style={{
                    display: "flex",
                    gap: "12px",
                    flexWrap: "wrap",
                    alignItems: "center",
                }}
            >
                <input
                    type="search"
                    placeholder="Search SHA-256 hash, Version/File/Photo ID, or path…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    style={{ ...inputStyle, minWidth: "280px", flex: "1 1 280px" }}
                />

                <label
                    style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                        fontSize: "13.5px",
                        color: "var(--text-secondary)",
                        cursor: "pointer",
                    }}
                >
                    <input
                        type="checkbox"
                        checked={duplicatesOnly}
                        onChange={(e) => setDuplicatesOnly(e.target.checked)}
                    />
                    Shared SHA-256 only (duplicates &amp; conflicts)
                </label>

                {data && (
                    <span style={{ fontSize: "13px", color: "var(--text-muted)" }}>
                        {data.total.toLocaleString()} version(s)
                    </span>
                )}
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && (
                <p style={{ color: "var(--text-muted)" }}>Loading file versions…</p>
            )}
            {!error && data && data.file_versions.length === 0 && (
                <EmptyState message="No FileVersions match the current filter." />
            )}

            {!error && data && data.file_versions.length > 0 && (
                <div style={tableCardStyle}>
                    <table style={tableStyle}>
                        <thead>
                            <tr>
                                <th style={thStyle}>Version</th>
                                <th style={thStyle}>SHA-256</th>
                                <th style={thStyle}>File &amp; Photo</th>
                                <th style={thStyle}>Size</th>
                                <th style={thStyle}>Hash Sharing</th>
                                <th style={thStyle}>Observed</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.file_versions.map((ver) => (
                                <tr key={ver.id} className="bilder-table-row">
                                    <td style={tdStyle}>
                                        <div
                                            style={{
                                                display: "flex",
                                                alignItems: "center",
                                                gap: "6px",
                                            }}
                                        >
                                            <EntityLink
                                                label={`Version #${ver.id}`}
                                                tone="purple"
                                                onClick={() =>
                                                    onNavigate(
                                                        "file-versions",
                                                        ver.id,
                                                    )
                                                }
                                            />
                                            {!ver.is_current_for_file && (
                                                <StatusBadge
                                                    value="cancelled"
                                                    label="Historical"
                                                />
                                            )}
                                        </div>
                                    </td>
                                    <td style={tdStyle}>
                                        <HashChip
                                            sha256={ver.sha256}
                                            onClick={() =>
                                                onNavigate("file-versions", ver.id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <div
                                            style={{
                                                display: "flex",
                                                alignItems: "center",
                                                gap: "6px",
                                                flexWrap: "wrap",
                                                marginBottom: "4px",
                                            }}
                                        >
                                            <EntityLink
                                                label={`File #${ver.file_id}`}
                                                tone="slate"
                                                onClick={() =>
                                                    onNavigate("files", ver.file_id)
                                                }
                                            />
                                            <EntityLink
                                                label={`Photo #${ver.photo_id}`}
                                                onClick={() =>
                                                    onNavigate(
                                                        "photos",
                                                        ver.photo_id,
                                                    )
                                                }
                                            />
                                        </div>
                                        <div
                                            style={{
                                                ...monoStyle,
                                                fontSize: "12px",
                                                color: "var(--text-secondary)",
                                                overflowWrap: "anywhere",
                                            }}
                                        >
                                            {ver.rel_path}
                                        </div>
                                    </td>
                                    <td style={{ ...tdStyle, whiteSpace: "nowrap" }}>
                                        {formatBytes(ver.size_bytes)}
                                    </td>
                                    <td style={tdStyle}>
                                        {ver.has_cross_photo_conflict ? (
                                            <StatusBadge
                                                value="hash_conflict"
                                                label={`Conflict (${ver.same_hash_photo_count} photos)`}
                                            />
                                        ) : ver.same_hash_file_count > 1 ? (
                                            <StatusBadge
                                                value="version_created"
                                                label={`Duplicate (${ver.same_hash_file_count} files)`}
                                            />
                                        ) : (
                                            <span
                                                style={{
                                                    color: "#94a3b8",
                                                    fontSize: "12px",
                                                }}
                                            >
                                                Unique
                                            </span>
                                        )}
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            fontSize: "12.5px",
                                            color: "var(--text-muted)",
                                            whiteSpace: "nowrap",
                                        }}
                                    >
                                        {formatTimestamp(ver.observed_at)}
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

function FileVersionDetail({
    dataset,
    versionId,
    onNavigate,
}: {
    dataset: InspectorDataset;
    versionId: number;
    onNavigate: NavigateInspectorFn;
}) {
    const [data, setData] = useState<FileVersionDetailResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorFileVersionDetail(versionId, dataset)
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
                            : `Could not load FileVersion #${versionId}.`,
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, versionId]);

    if (error) {
        return (
            <div>
                <BackBar
                    label="Back to FileVersions"
                    onBack={() => onNavigate("file-versions")}
                />
                <ErrorBanner message={error} />
            </div>
        );
    }

    if (!data) {
        return <p style={{ color: "var(--text-muted)" }}>Loading FileVersion #{versionId}…</p>;
    }

    const {
        file_version,
        has_cross_photo_conflict,
        distinct_photo_count,
        same_sha256_versions,
        file_version_history,
        metadata_observations = [],
        events,
    } = data;

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
            <BackBar
                label="Back to FileVersions"
                onBack={() => onNavigate("file-versions")}
                right={
                    <StatusBadge
                        value={file_version.is_current_for_file ? "active" : "cancelled"}
                        label={
                            file_version.is_current_for_file
                                ? "Current FileVersion"
                                : "Historical FileVersion"
                        }
                    />
                }
            />

            <section style={cardStyle}>
                <h2 style={{ margin: "0 0 14px", fontSize: "20px" }}>
                    FileVersion #{file_version.id}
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
                    <dt style={{ color: "var(--text-muted)" }}>SHA-256</dt>
                    <dd style={{ margin: 0 }}>
                        <HashChip sha256={file_version.sha256} full />
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Size</dt>
                    <dd style={{ margin: 0 }}>
                        {formatBytes(file_version.size_bytes)} (
                        {file_version.size_bytes.toLocaleString()} bytes)
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Tracked File</dt>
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
                            label={`File #${file_version.file_id}`}
                            tone="slate"
                            onClick={() =>
                                onNavigate("files", file_version.file_id)
                            }
                        />
                        <code style={monoStyle}>{file_version.rel_path}</code>
                        <StatusBadge value={file_version.file_state} />
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Logical Photo</dt>
                    <dd
                        style={{
                            margin: 0,
                            display: "flex",
                            alignItems: "center",
                            gap: "8px",
                        }}
                    >
                        <EntityLink
                            label={`Photo #${file_version.photo_id}`}
                            onClick={() =>
                                onNavigate("photos", file_version.photo_id)
                            }
                        />
                        <StatusBadge value={file_version.photo_status} />
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Scan Root</dt>
                    <dd style={{ margin: 0 }}>
                        <EntityLink
                            label={
                                file_version.scan_root_label ??
                                `Root #${file_version.scan_root_id}`
                            }
                            tone="slate"
                            onClick={() =>
                                onNavigate("scan-roots", file_version.scan_root_id)
                            }
                        />
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Filesystem mtime</dt>
                    <dd style={{ margin: 0 }}>
                        {formatTimestamp(file_version.filesystem_mtime)}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Observed At</dt>
                    <dd style={{ margin: 0 }}>
                        {formatTimestamp(file_version.observed_at)}
                    </dd>
                </dl>
            </section>

            <section>
                <div
                    style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "10px",
                        marginBottom: "10px",
                        flexWrap: "wrap",
                    }}
                >
                    <h3 style={{ margin: 0, fontSize: "16px" }}>
                        All Observed Files Sharing This SHA-256 (
                        {same_sha256_versions.length})
                    </h3>
                    {has_cross_photo_conflict && (
                        <StatusBadge
                            value="hash_conflict"
                            label={`Cross-photo conflict (${distinct_photo_count} distinct Photos)`}
                        />
                    )}
                </div>
                <div style={tableCardStyle}>
                    <table style={tableStyle}>
                        <thead>
                            <tr>
                                <th style={thStyle}>Version</th>
                                <th style={thStyle}>Photo</th>
                                <th style={thStyle}>File</th>
                                <th style={thStyle}>Path</th>
                                <th style={thStyle}>State</th>
                                <th style={thStyle}>Observed</th>
                            </tr>
                        </thead>
                        <tbody>
                            {same_sha256_versions.map((item) => (
                                <tr
                                    key={item.id}
                                    style={{
                                        background: item.is_selected
                                            ? "#f8fafc"
                                            : undefined,
                                    }}
                                >
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Version #${item.id}`}
                                            tone="purple"
                                            onClick={() =>
                                                onNavigate("file-versions", item.id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Photo #${item.photo_id}`}
                                            tone={
                                                has_cross_photo_conflict
                                                    ? "red"
                                                    : "blue"
                                            }
                                            onClick={() =>
                                                onNavigate("photos", item.photo_id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`File #${item.file_id}`}
                                            tone="slate"
                                            onClick={() =>
                                                onNavigate("files", item.file_id)
                                            }
                                        />
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            ...monoStyle,
                                            overflowWrap: "anywhere",
                                        }}
                                    >
                                        {item.rel_path}
                                    </td>
                                    <td style={tdStyle}>
                                        <StatusBadge value={item.file_state} />
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            fontSize: "12.5px",
                                            color: "var(--text-muted)",
                                        }}
                                    >
                                        {formatTimestamp(item.observed_at)}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </section>

            {file_version_history.length > 1 && (
                <section style={cardStyle}>
                    <h3 style={{ margin: "0 0 10px", fontSize: "15.5px" }}>
                        Other Versions Observed at File #{file_version.file_id} (
                        {file_version_history.length})
                    </h3>
                    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                        {file_version_history.map((vh) => (
                            <div
                                key={vh.id}
                                style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: "10px",
                                    flexWrap: "wrap",
                                    fontSize: "13px",
                                }}
                            >
                                <EntityLink
                                    label={`Version #${vh.id}`}
                                    tone="purple"
                                    onClick={() =>
                                        onNavigate("file-versions", vh.id)
                                    }
                                />
                                <StatusBadge
                                    value={vh.is_current ? "active" : "cancelled"}
                                    label={vh.is_current ? "Current" : "Historical"}
                                />
                                <HashChip sha256={vh.sha256} />
                                <span>{formatBytes(vh.size_bytes)}</span>
                                <span style={{ color: "var(--text-muted)" }}>
                                    {formatTimestamp(vh.observed_at)}
                                </span>
                            </div>
                        ))}
                    </div>
                </section>
            )}

            {metadata_observations.length > 0 && (
                <section>
                    <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                        Extracted Metadata Observations (
                        {metadata_observations.length})
                    </h3>
                    <div style={tableCardStyle}>
                        <table style={tableStyle}>
                            <thead>
                                <tr>
                                    <th style={thStyle}>Field</th>
                                    <th style={thStyle}>Source</th>
                                    <th style={thStyle}>Value</th>
                                    <th style={thStyle}>Confidence</th>
                                    <th style={thStyle}>Evidence</th>
                                </tr>
                            </thead>
                            <tbody>
                                {metadata_observations.map((obs) => (
                                    <tr key={obs.id}>
                                        <td style={{ ...tdStyle, ...monoStyle }}>
                                            {obs.field_name}
                                        </td>
                                        <td style={tdStyle}>
                                            <StatusBadge value={obs.source_type} />
                                        </td>
                                        <td
                                            style={{
                                                ...tdStyle,
                                                ...monoStyle,
                                                overflowWrap: "anywhere",
                                            }}
                                        >
                                            {obs.value_text}
                                        </td>
                                        <td style={tdStyle}>
                                            {obs.confidence.toFixed(2)}
                                        </td>
                                        <td
                                            style={{
                                                ...tdStyle,
                                                ...monoStyle,
                                                fontSize: "11.5px",
                                                color: "var(--text-muted)",
                                                overflowWrap: "anywhere",
                                            }}
                                        >
                                            {obs.evidence
                                                ? typeof obs.evidence === "string"
                                                    ? obs.evidence
                                                    : JSON.stringify(obs.evidence)
                                                : "—"}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </section>
            )}

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Related Audit Events ({events.length})
                </h3>
                <EventTable events={events} onNavigate={onNavigate} />
            </section>
        </div>
    );
}
