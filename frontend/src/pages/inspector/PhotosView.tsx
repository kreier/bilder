import { useEffect, useState } from "react";

import {
    getInspectorPhotoDetail,
    getInspectorPhotos,
    type InspectorDataset,
    type PhotoDetailResponse,
    type PhotosListResponse,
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
    JsonBlock,
    monoStyle,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
    type NavigateInspectorFn,
} from "./shared";

interface PhotosViewProps {
    dataset: InspectorDataset;
    selectedId?: number;
    initialStatus?: string;
    onNavigate: NavigateInspectorFn;
}

export function PhotosView({
    dataset,
    selectedId,
    initialStatus = "",
    onNavigate,
}: PhotosViewProps) {
    if (selectedId !== undefined) {
        return (
            <PhotoDetail
                dataset={dataset}
                photoId={selectedId}
                onNavigate={onNavigate}
            />
        );
    }

    return (
        <PhotoList
            dataset={dataset}
            initialStatus={initialStatus}
            onNavigate={onNavigate}
        />
    );
}

function PhotoList({
    dataset,
    initialStatus,
    onNavigate,
}: {
    dataset: InspectorDataset;
    initialStatus: string;
    onNavigate: NavigateInspectorFn;
}) {
    const [status, setStatus] = useState(initialStatus);
    const [search, setSearch] = useState("");
    const [data, setData] = useState<PhotosListResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorPhotos({
            dataset,
            status: status || undefined,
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
                            : "Could not load photos.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, status, search]);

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
                    aria-label="Filter by photo status"
                    value={status}
                    onChange={(e) => setStatus(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All statuses</option>
                    <option value="active">active</option>
                    <option value="missing">missing</option>
                    <option value="quarantined">quarantined</option>
                </select>

                <input
                    type="search"
                    placeholder="Search by Photo ID, path, filename, or SHA-256…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    style={{ ...inputStyle, minWidth: "280px", flex: "1 1 280px" }}
                />

                {data && (
                    <span style={{ fontSize: "13px", color: "#64748b" }}>
                        {data.total.toLocaleString()} logical photo(s)
                    </span>
                )}
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && <p style={{ color: "#64748b" }}>Loading photos…</p>}
            {!error && data && data.photos.length === 0 && (
                <EmptyState message="No logical Photos match the current filter." />
            )}

            {!error && data && data.photos.length > 0 && (
                <div style={tableCardStyle}>
                    <table style={tableStyle}>
                        <thead>
                            <tr>
                                <th style={thStyle}>Photo</th>
                                <th style={thStyle}>Status</th>
                                <th style={thStyle}>Primary Tracked Path</th>
                                <th style={thStyle}>Backing Files</th>
                                <th style={thStyle}>Provenance / Signals</th>
                                <th style={thStyle}>Updated</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.photos.map((photo) => (
                                <tr key={photo.id} className="bilder-table-row">
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Photo #${photo.id}`}
                                            onClick={() =>
                                                onNavigate("photos", photo.id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <StatusBadge value={photo.status} />
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            ...monoStyle,
                                            overflowWrap: "anywhere",
                                        }}
                                    >
                                        {photo.primary_rel_path ?? (
                                            <span style={{ color: "#94a3b8" }}>
                                                No files
                                            </span>
                                        )}
                                    </td>
                                    <td style={tdStyle}>
                                        <strong>{photo.file_count}</strong>{" "}
                                        <span style={{ color: "#64748b", fontSize: "12px" }}>
                                            ({photo.present_file_count} present
                                            {photo.missing_file_count > 0
                                                ? `, ${photo.missing_file_count} missing`
                                                : ""}
                                            )
                                        </span>
                                    </td>
                                    <td style={tdStyle}>
                                        <div
                                            style={{
                                                display: "flex",
                                                flexWrap: "wrap",
                                                gap: "6px",
                                            }}
                                        >
                                            {photo.has_duplicates && (
                                                <StatusBadge
                                                    value="version_created"
                                                    label="Physical duplicates"
                                                />
                                            )}
                                            {!photo.has_duplicates &&
                                                photo.file_count > 1 && (
                                                    <StatusBadge
                                                        value="classified"
                                                        label="Multi-representation"
                                                    />
                                                )}
                                            {photo.source_count > 0 && (
                                                <StatusBadge
                                                    value="file_moved"
                                                    label={`Derived (${photo.source_count} source${photo.source_count > 1 ? "s" : ""})`}
                                                />
                                            )}
                                            {photo.derivative_count > 0 && (
                                                <StatusBadge
                                                    value="classified"
                                                    label={`${photo.derivative_count} derivative${photo.derivative_count > 1 ? "s" : ""}`}
                                                />
                                            )}
                                            {photo.has_hash_conflict && (
                                                <StatusBadge
                                                    value="hash_conflict"
                                                    label="Hash conflict"
                                                />
                                            )}
                                            {!photo.has_duplicates &&
                                                photo.file_count <= 1 &&
                                                photo.source_count === 0 &&
                                                photo.derivative_count === 0 &&
                                                !photo.has_hash_conflict && (
                                                    <span
                                                        style={{
                                                            color: "#94a3b8",
                                                            fontSize: "12px",
                                                        }}
                                                    >
                                                        Standard
                                                    </span>
                                                )}
                                        </div>
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            fontSize: "12.5px",
                                            color: "#64748b",
                                            whiteSpace: "nowrap",
                                        }}
                                    >
                                        {formatTimestamp(photo.updated_at)}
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

function PhotoDetail({
    dataset,
    photoId,
    onNavigate,
}: {
    dataset: InspectorDataset;
    photoId: number;
    onNavigate: NavigateInspectorFn;
}) {
    const [data, setData] = useState<PhotoDetailResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorPhotoDetail(photoId, dataset)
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
                            : `Could not load Photo #${photoId}.`,
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, photoId]);

    if (error) {
        return (
            <div>
                <BackBar
                    label="Back to Photos"
                    onBack={() => onNavigate("photos")}
                />
                <ErrorBanner message={error} />
            </div>
        );
    }

    if (!data) {
        return <p style={{ color: "#64748b" }}>Loading Photo #{photoId}…</p>;
    }

    const {
        photo,
        summary_notes,
        files,
        derivations,
        promoted_findings,
        hash_conflicts,
        events,
    } = data;

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
            <BackBar
                label="Back to Photos"
                onBack={() => onNavigate("photos")}
                right={<StatusBadge value={photo.status} />}
            />

            <section style={cardStyle}>
                <div
                    style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "baseline",
                        flexWrap: "wrap",
                        gap: "12px",
                        marginBottom: "14px",
                    }}
                >
                    <h2 style={{ margin: 0, fontSize: "20px" }}>
                        Logical Photo #{photo.id}
                    </h2>
                    <div style={{ fontSize: "12.5px", color: "#64748b" }}>
                        Created {formatTimestamp(photo.created_at)} · Updated{" "}
                        {formatTimestamp(photo.updated_at)}
                    </div>
                </div>

                <div
                    style={{
                        background: "#f8fafc",
                        border: "1px solid #e2e8f0",
                        borderRadius: "8px",
                        padding: "12px 14px",
                    }}
                >
                    <div
                        style={{
                            fontSize: "11.5px",
                            fontWeight: 700,
                            textTransform: "uppercase",
                            letterSpacing: "0.05em",
                            color: "#64748b",
                            marginBottom: "6px",
                        }}
                    >
                        Catalogue Explanation
                    </div>
                    <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13.5px" }}>
                        {summary_notes.map((note, idx) => (
                            <li key={idx} style={{ marginBottom: "4px" }}>
                                {note}
                            </li>
                        ))}
                    </ul>
                </div>
            </section>

            {hash_conflicts.length > 0 && (
                <section
                    style={{
                        ...cardStyle,
                        background: "#fef2f2",
                        borderColor: "#fecaca",
                    }}
                >
                    <h3 style={{ margin: "0 0 10px", fontSize: "15px", color: "#991b1b" }}>
                        Hash Conflict Flagged (Human Review Required)
                    </h3>
                    <p style={{ margin: "0 0 12px", fontSize: "13.5px", color: "#7f1d1d" }}>
                        This Photo shares an exact SHA-256 byte hash with one or more
                        distinct Photos. Per Phase 2A rules, conflicting Photos are not
                        silently merged.
                    </p>
                    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                        {hash_conflicts.map((conflict) => (
                            <div
                                key={`${conflict.photo_id}-${conflict.file_id}`}
                                style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: "10px",
                                    flexWrap: "wrap",
                                    background: "#ffffff",
                                    border: "1px solid #fecaca",
                                    borderRadius: "8px",
                                    padding: "10px 12px",
                                    fontSize: "13px",
                                }}
                            >
                                <EntityLink
                                    label={`Photo #${conflict.photo_id}`}
                                    tone="red"
                                    onClick={() =>
                                        onNavigate("photos", conflict.photo_id)
                                    }
                                />
                                <EntityLink
                                    label={`File #${conflict.file_id}`}
                                    tone="slate"
                                    onClick={() =>
                                        onNavigate("files", conflict.file_id)
                                    }
                                />
                                <code style={monoStyle}>{conflict.rel_path}</code>
                                <HashChip
                                    sha256={conflict.sha256}
                                    onClick={() =>
                                        onNavigate(
                                            "file-versions",
                                            conflict.file_version_id,
                                        )
                                    }
                                />
                            </div>
                        ))}
                    </div>
                </section>
            )}

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Associated Physical Files ({files.length})
                </h3>
                {files.length === 0 ? (
                    <EmptyState message="No physical files are linked to this Photo." />
                ) : (
                    <div style={tableCardStyle}>
                        <table style={tableStyle}>
                            <thead>
                                <tr>
                                    <th style={thStyle}>File</th>
                                    <th style={thStyle}>State</th>
                                    <th style={thStyle}>Relative Path</th>
                                    <th style={thStyle}>Scan Root</th>
                                    <th style={thStyle}>Current FileVersion</th>
                                    <th style={thStyle}>Size</th>
                                    <th style={thStyle}>Versions</th>
                                </tr>
                            </thead>
                            <tbody>
                                {files.map((file) => (
                                    <tr key={file.id}>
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
                                                    <EntityLink
                                                        label={`v#${file.current_version.id}`}
                                                        tone="purple"
                                                        onClick={() =>
                                                            onNavigate(
                                                                "file-versions",
                                                                file.current_version!.id,
                                                            )
                                                        }
                                                    />
                                                    <HashChip
                                                        sha256={
                                                            file.current_version.sha256
                                                        }
                                                        onClick={() =>
                                                            onNavigate(
                                                                "file-versions",
                                                                file.current_version!.id,
                                                            )
                                                        }
                                                    />
                                                </div>
                                            ) : (
                                                "—"
                                            )}
                                        </td>
                                        <td style={{ ...tdStyle, whiteSpace: "nowrap" }}>
                                            {formatBytes(
                                                file.current_version?.size_bytes,
                                            )}
                                        </td>
                                        <td style={tdStyle}>{file.version_count}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>

            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
                    gap: "16px",
                }}
            >
                <section style={cardStyle}>
                    <h3 style={{ margin: "0 0 12px", fontSize: "15.5px" }}>
                        Source Photos ({derivations.sources.length})
                    </h3>
                    {derivations.sources.length === 0 ? (
                        <p style={{ margin: 0, color: "#64748b", fontSize: "13.5px" }}>
                            This Photo is not derived from any parent Photo.
                        </p>
                    ) : (
                        <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                            {derivations.sources.map((src) => (
                                <div
                                    key={src.id}
                                    style={{
                                        border: "1px solid #e2e8f0",
                                        borderRadius: "8px",
                                        padding: "12px",
                                    }}
                                >
                                    <div
                                        style={{
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "8px",
                                            flexWrap: "wrap",
                                            marginBottom: "6px",
                                        }}
                                    >
                                        <EntityLink
                                            label={`Photo #${src.photo_id}`}
                                            onClick={() =>
                                                onNavigate("photos", src.photo_id)
                                            }
                                        />
                                        <StatusBadge value="file_moved" label={src.derivation_type} />
                                        <StatusBadge value={src.photo_status} />
                                    </div>
                                    {src.primary_rel_path && (
                                        <div
                                            style={{
                                                ...monoStyle,
                                                color: "#475569",
                                                marginBottom: "8px",
                                            }}
                                        >
                                            {src.primary_rel_path}
                                        </div>
                                    )}
                                    {src.evidence && <JsonBlock data={src.evidence} />}
                                </div>
                            ))}
                        </div>
                    )}
                </section>

                <section style={cardStyle}>
                    <h3 style={{ margin: "0 0 12px", fontSize: "15.5px" }}>
                        Derived Photos ({derivations.derivatives.length})
                    </h3>
                    {derivations.derivatives.length === 0 ? (
                        <p style={{ margin: 0, color: "#64748b", fontSize: "13.5px" }}>
                            No derived Photos reference this Photo as a source.
                        </p>
                    ) : (
                        <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                            {derivations.derivatives.map((der) => (
                                <div
                                    key={der.id}
                                    style={{
                                        border: "1px solid #e2e8f0",
                                        borderRadius: "8px",
                                        padding: "12px",
                                    }}
                                >
                                    <div
                                        style={{
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "8px",
                                            flexWrap: "wrap",
                                            marginBottom: "6px",
                                        }}
                                    >
                                        <EntityLink
                                            label={`Photo #${der.photo_id}`}
                                            onClick={() =>
                                                onNavigate("photos", der.photo_id)
                                            }
                                        />
                                        <StatusBadge value="classified" label={der.derivation_type} />
                                        <StatusBadge value={der.photo_status} />
                                    </div>
                                    {der.primary_rel_path && (
                                        <div
                                            style={{
                                                ...monoStyle,
                                                color: "#475569",
                                                marginBottom: "8px",
                                            }}
                                        >
                                            {der.primary_rel_path}
                                        </div>
                                    )}
                                    {der.evidence && <JsonBlock data={der.evidence} />}
                                </div>
                            ))}
                        </div>
                    )}
                </section>
            </div>

            {promoted_findings.length > 0 && (
                <section style={cardStyle}>
                    <h3 style={{ margin: "0 0 10px", fontSize: "15.5px" }}>
                        Finding Provenance
                    </h3>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "10px" }}>
                        {promoted_findings.map((fn) => (
                            <div
                                key={fn.id}
                                style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: "8px",
                                    fontSize: "13.5px",
                                }}
                            >
                                <EntityLink
                                    label={`Finding #${fn.id}`}
                                    tone="amber"
                                    onClick={() => onNavigate("findings", fn.id)}
                                />
                                <span>
                                    originally discovered as{" "}
                                    <code style={monoStyle}>{fn.rel_path}</code> (
                                    {fn.classification ?? fn.state}) in
                                </span>
                                <EntityLink
                                    label={`Run #${fn.scan_run_id}`}
                                    tone="slate"
                                    onClick={() =>
                                        onNavigate("scan-runs", fn.scan_run_id)
                                    }
                                />
                            </div>
                        ))}
                    </div>
                </section>
            )}

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Chronological Event History ({events.length})
                </h3>
                <EventTable events={events} onNavigate={onNavigate} />
            </section>
        </div>
    );
}
