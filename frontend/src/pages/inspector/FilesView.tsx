import { useEffect, useState } from "react";

import {
    getInspectorFileDetail,
    getInspectorFiles,
    getInspectorScanRoots,
    type FileDetailResponse,
    type FilesListResponse,
    type InspectorDataset,
    type ScanRootSummary,
} from "../../api/inspector";
import {
    BackBar,
    cardStyle,
    EmptyState,
    EntityLink,
    ErrorBanner,
    EventTable,
    formatBytes,
    formatBytesDelta,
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

interface FilesViewProps {
    dataset: InspectorDataset;
    selectedId?: number;
    initialState?: string;
    initialRootId?: string;
    onNavigate: NavigateInspectorFn;
}

export function FilesView({
    dataset,
    selectedId,
    initialState = "",
    initialRootId = "",
    onNavigate,
}: FilesViewProps) {
    if (selectedId !== undefined) {
        return (
            <FileDetail
                dataset={dataset}
                fileId={selectedId}
                onNavigate={onNavigate}
            />
        );
    }

    return (
        <FileList
            dataset={dataset}
            initialState={initialState}
            initialRootId={initialRootId}
            onNavigate={onNavigate}
        />
    );
}

function FileList({
    dataset,
    initialState,
    initialRootId,
    onNavigate,
}: {
    dataset: InspectorDataset;
    initialState: string;
    initialRootId: string;
    onNavigate: NavigateInspectorFn;
}) {
    const [state, setState] = useState(initialState);
    const [rootId, setRootId] = useState(initialRootId);
    const [search, setSearch] = useState("");
    const [roots, setRoots] = useState<ScanRootSummary[]>([]);
    const [data, setData] = useState<FilesListResponse | null>(null);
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
                // Non-fatal; root filter simply stays empty.
            });
        return () => {
            active = false;
        };
    }, [dataset]);

    useEffect(() => {
        let active = true;
        getInspectorFiles({
            dataset,
            state: state || undefined,
            scan_root_id: rootId ? Number(rootId) : undefined,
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
                            : "Could not load files.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, state, rootId, search]);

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
                    aria-label="Filter by file state"
                    value={state}
                    onChange={(e) => setState(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All states</option>
                    <option value="present">present</option>
                    <option value="missing">missing</option>
                    <option value="excluded">excluded</option>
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

                <input
                    type="search"
                    placeholder="Search path, filename, File/Photo ID, or SHA-256…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    style={{ ...inputStyle, minWidth: "260px", flex: "1 1 260px" }}
                />

                {data && (
                    <span style={{ fontSize: "13px", color: "var(--text-muted)" }}>
                        {data.total.toLocaleString()} physical file(s)
                    </span>
                )}
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && <p style={{ color: "var(--text-muted)" }}>Loading files…</p>}
            {!error && data && data.files.length === 0 && (
                <EmptyState message="No physical Files match the current filter." />
            )}

            {!error && data && data.files.length > 0 && (
                <div style={tableCardStyle}>
                    <table style={tableStyle}>
                        <thead>
                            <tr>
                                <th style={thStyle}>File</th>
                                <th style={thStyle}>Photo</th>
                                <th style={thStyle}>State</th>
                                <th style={thStyle}>Relative Path</th>
                                <th style={thStyle}>Scan Root</th>
                                <th style={thStyle}>Current Version</th>
                                <th style={thStyle}>Size</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.files.map((file) => (
                                <tr key={file.id} className="bilder-table-row">
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`File #${file.id}`}
                                            tone="slate"
                                            onClick={() =>
                                                onNavigate("files", file.id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Photo #${file.photo_id}`}
                                            onClick={() =>
                                                onNavigate("photos", file.photo_id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <StatusBadge value={file.state} />
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            ...monoStyle,
                                            overflowWrap: "anywhere",
                                        }}
                                    >
                                        {file.rel_path}
                                    </td>
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={
                                                file.scan_root_label ??
                                                `Root #${file.scan_root_id}`
                                            }
                                            tone="slate"
                                            onClick={() =>
                                                onNavigate(
                                                    "scan-roots",
                                                    file.scan_root_id,
                                                )
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        {file.current_version ? (
                                            <div
                                                style={{
                                                    display: "flex",
                                                    alignItems: "center",
                                                    gap: "6px",
                                                    flexWrap: "wrap",
                                                }}
                                            >
                                                <HashChip
                                                    sha256={file.current_version.sha256}
                                                    onClick={() =>
                                                        onNavigate(
                                                            "file-versions",
                                                            file.current_version!.id,
                                                        )
                                                    }
                                                />
                                                {file.version_count > 1 && (
                                                    <StatusBadge
                                                        value="file_modified"
                                                        label={`${file.version_count} versions`}
                                                    />
                                                )}
                                            </div>
                                        ) : (
                                            "—"
                                        )}
                                    </td>
                                    <td style={{ ...tdStyle, whiteSpace: "nowrap" }}>
                                        {formatBytes(file.current_version?.size_bytes)}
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

function FileDetail({
    dataset,
    fileId,
    onNavigate,
}: {
    dataset: InspectorDataset;
    fileId: number;
    onNavigate: NavigateInspectorFn;
}) {
    const [data, setData] = useState<FileDetailResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorFileDetail(fileId, dataset)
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
                            : `Could not load File #${fileId}.`,
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, fileId]);

    if (error) {
        return (
            <div>
                <BackBar
                    label="Back to Files"
                    onBack={() => onNavigate("files")}
                />
                <ErrorBanner message={error} />
            </div>
        );
    }

    if (!data) {
        return <p style={{ color: "var(--text-muted)" }}>Loading File #{fileId}…</p>;
    }

    const { file, versions, sibling_files, promoted_from_finding, events } = data;

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
            <BackBar
                label="Back to Files"
                onBack={() => onNavigate("files")}
                right={<StatusBadge value={file.state} />}
            />

            <section style={cardStyle}>
                <h2 style={{ margin: "0 0 14px", fontSize: "20px" }}>
                    Physical File #{file.id}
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
                            label={`Photo #${file.photo_id}`}
                            onClick={() => onNavigate("photos", file.photo_id)}
                        />
                        <StatusBadge value={file.photo_status} />
                    </dd>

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
                                file.scan_root_label ??
                                `Root #${file.scan_root_id}`
                            }
                            tone="slate"
                            onClick={() =>
                                onNavigate("scan-roots", file.scan_root_id)
                            }
                        />
                        <code style={{ ...monoStyle, color: "var(--text-muted)" }}>
                            {file.scan_root_path}
                        </code>
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Tracked Path</dt>
                    <dd style={{ margin: 0, ...monoStyle, overflowWrap: "anywhere" }}>
                        {file.rel_path}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Filename</dt>
                    <dd style={{ margin: 0, ...monoStyle }}>{file.filename}</dd>

                    <dt style={{ color: "var(--text-muted)" }}>First Tracked</dt>
                    <dd style={{ margin: 0 }}>{formatTimestamp(file.created_at)}</dd>

                    <dt style={{ color: "var(--text-muted)" }}>Last Updated</dt>
                    <dd style={{ margin: 0 }}>{formatTimestamp(file.updated_at)}</dd>
                </dl>
            </section>

            {promoted_from_finding && (
                <section
                    style={{
                        ...cardStyle,
                        background: "var(--accent-soft)",
                        borderColor: "var(--accent-border)",
                    }}
                >
                    <div
                        style={{
                            display: "flex",
                            alignItems: "center",
                            gap: "10px",
                            flexWrap: "wrap",
                            fontSize: "13.5px",
                        }}
                    >
                        <strong>Promoted from Finding:</strong>
                        <EntityLink
                            label={`Finding #${promoted_from_finding.id}`}
                            tone="amber"
                            onClick={() =>
                                onNavigate("findings", promoted_from_finding.id)
                            }
                        />
                        <span>
                            ({promoted_from_finding.classification ?? "classified"}) —
                            originally discovered in
                        </span>
                        <EntityLink
                            label={`Run #${promoted_from_finding.scan_run_id}`}
                            tone="slate"
                            onClick={() =>
                                onNavigate(
                                    "scan-runs",
                                    promoted_from_finding.scan_run_id,
                                )
                            }
                        />
                    </div>
                </section>
            )}

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    FileVersion History ({versions.length})
                </h3>
                {versions.length === 0 ? (
                    <EmptyState message="No FileVersions recorded for this File." />
                ) : (
                    <div style={tableCardStyle}>
                        <table style={tableStyle}>
                            <thead>
                                <tr>
                                    <th style={thStyle}>Version</th>
                                    <th style={thStyle}>State</th>
                                    <th style={thStyle}>SHA-256</th>
                                    <th style={thStyle}>Size</th>
                                    <th style={thStyle}>Filesystem mtime</th>
                                    <th style={thStyle}>Observed</th>
                                </tr>
                            </thead>
                            <tbody>
                                {versions.map((ver) => {
                                    const delta = formatBytesDelta(
                                        ver.size_delta_bytes,
                                    );
                                    return (
                                        <tr key={ver.id}>
                                            <td style={tdStyle}>
                                                <EntityLink
                                                    label={`Version #${ver.id} (v${ver.version_number})`}
                                                    tone="purple"
                                                    onClick={() =>
                                                        onNavigate(
                                                            "file-versions",
                                                            ver.id,
                                                        )
                                                    }
                                                />
                                            </td>
                                            <td style={tdStyle}>
                                                <StatusBadge
                                                    value={
                                                        ver.is_current
                                                            ? "active"
                                                            : "cancelled"
                                                    }
                                                    label={
                                                        ver.is_current
                                                            ? "Current"
                                                            : "Historical"
                                                    }
                                                />
                                            </td>
                                            <td style={tdStyle}>
                                                <HashChip
                                                    sha256={ver.sha256}
                                                    onClick={() =>
                                                        onNavigate(
                                                            "file-versions",
                                                            ver.id,
                                                        )
                                                    }
                                                />
                                            </td>
                                            <td
                                                style={{
                                                    ...tdStyle,
                                                    whiteSpace: "nowrap",
                                                }}
                                            >
                                                {formatBytes(ver.size_bytes)}
                                                {delta && (
                                                    <span
                                                        style={{
                                                            marginLeft: "6px",
                                                            fontSize: "12px",
                                                            color: "var(--warn-fg)",
                                                        }}
                                                    >
                                                        ({delta})
                                                    </span>
                                                )}
                                            </td>
                                            <td
                                                style={{
                                                    ...tdStyle,
                                                    fontSize: "12.5px",
                                                    color: "var(--text-secondary)",
                                                    whiteSpace: "nowrap",
                                                }}
                                            >
                                                {formatTimestamp(
                                                    ver.filesystem_mtime,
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
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>

            {sibling_files.length > 0 && (
                <section style={cardStyle}>
                    <h3 style={{ margin: "0 0 10px", fontSize: "15.5px" }}>
                        Other Physical Files for Photo #{file.photo_id} (
                        {sibling_files.length})
                    </h3>
                    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                        {sibling_files.map((sib) => (
                            <div
                                key={sib.id}
                                style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: "10px",
                                    flexWrap: "wrap",
                                    fontSize: "13px",
                                }}
                            >
                                <EntityLink
                                    label={`File #${sib.id}`}
                                    tone="slate"
                                    onClick={() => onNavigate("files", sib.id)}
                                />
                                <StatusBadge value={sib.state} />
                                <code style={monoStyle}>{sib.rel_path}</code>
                                <span style={{ color: "var(--text-muted)" }}>
                                    {formatBytes(sib.current_size_bytes)}
                                </span>
                            </div>
                        ))}
                    </div>
                </section>
            )}

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Path &amp; Observation History ({events.length})
                </h3>
                <EventTable events={events} onNavigate={onNavigate} />
            </section>
        </div>
    );
}
