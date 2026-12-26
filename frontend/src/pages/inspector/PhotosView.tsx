import { useCallback, useEffect, useState } from "react";

import {
    getInspectorPhotoDetail,
    getInspectorPhotos,
    revertManualPhotoMetadata,
    setManualPhotoMetadata,
    type CanonicalPhotoMetadata,
    type InspectorDataset,
    type PhotoDetailResponse,
    type PhotosListResponse,
} from "../../api/inspector";
import {
    BackBar,
    buttonStyle,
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

const MANUAL_FIELD_OPTIONS: Array<{ value: string; label: string; placeholder: string }> = [
    { value: "title", label: "Title", placeholder: "e.g. Summer in the Alps" },
    { value: "description", label: "Description", placeholder: "Short description or caption" },
    { value: "captured_at", label: "Capture Date (ISO-8601)", placeholder: "2024-05-12T14:22:00+02:00" },
    { value: "rating", label: "Rating (0-5)", placeholder: "5" },
    { value: "keywords", label: "Keywords (comma-separated)", placeholder: "family, vacation, mountains" },
    { value: "camera_make", label: "Camera Make", placeholder: "Nikon" },
    { value: "camera_model", label: "Camera Model", placeholder: "Nikon Z6 II" },
    { value: "lens_model", label: "Lens Model", placeholder: "NIKKOR Z 24-70mm f/4 S" },
    { value: "gps_latitude", label: "GPS Latitude", placeholder: "48.135125" },
    { value: "gps_longitude", label: "GPS Longitude", placeholder: "11.581981" },
];

interface PhotosViewProps {
    dataset: InspectorDataset;
    selectedId?: number;
    initialStatus?: string;
    initialHasGps?: boolean;
    initialHasConflicts?: boolean;
    onNavigate: NavigateInspectorFn;
}

export function PhotosView({
    dataset,
    selectedId,
    initialStatus = "",
    initialHasGps = false,
    initialHasConflicts = false,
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
            initialHasGps={initialHasGps}
            initialHasConflicts={initialHasConflicts}
            onNavigate={onNavigate}
        />
    );
}

function PhotoList({
    dataset,
    initialStatus,
    initialHasGps,
    initialHasConflicts,
    onNavigate,
}: {
    dataset: InspectorDataset;
    initialStatus: string;
    initialHasGps: boolean;
    initialHasConflicts: boolean;
    onNavigate: NavigateInspectorFn;
}) {
    const [status, setStatus] = useState(initialStatus);
    const [camera, setCamera] = useState("");
    const [hasGps, setHasGps] = useState(initialHasGps);
    const [hasConflicts, setHasConflicts] = useState(initialHasConflicts);
    const [search, setSearch] = useState("");
    const [data, setData] = useState<PhotosListResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorPhotos({
            dataset,
            status: status || undefined,
            camera: camera || undefined,
            has_gps: hasGps || undefined,
            has_conflicts: hasConflicts || undefined,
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
    }, [dataset, status, camera, hasGps, hasConflicts, search]);

    const cameras = data?.available_cameras ?? [];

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

                {cameras.length > 0 && (
                    <select
                        aria-label="Filter by camera model"
                        value={camera}
                        onChange={(e) => setCamera(e.target.value)}
                        style={inputStyle}
                    >
                        <option value="">All cameras</option>
                        {cameras.map((cam) => (
                            <option key={cam} value={cam}>
                                {cam}
                            </option>
                        ))}
                    </select>
                )}

                <input
                    type="search"
                    placeholder="Search Photo ID, path, title, camera, lens, or SHA-256…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    style={{ ...inputStyle, minWidth: "260px", flex: "1 1 260px" }}
                />

                <label
                    style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "5px",
                        fontSize: "13px",
                        color: "var(--text-secondary)",
                        cursor: "pointer",
                    }}
                >
                    <input
                        type="checkbox"
                        checked={hasGps}
                        onChange={(e) => setHasGps(e.target.checked)}
                    />
                    Has GPS
                </label>

                <label
                    style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "5px",
                        fontSize: "13px",
                        color: "var(--text-secondary)",
                        cursor: "pointer",
                    }}
                >
                    <input
                        type="checkbox"
                        checked={hasConflicts}
                        onChange={(e) => setHasConflicts(e.target.checked)}
                    />
                    Metadata conflicts
                </label>

                {data && (
                    <span style={{ fontSize: "13px", color: "var(--text-muted)" }}>
                        {data.total.toLocaleString()} logical photo(s)
                    </span>
                )}
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && <p style={{ color: "var(--text-muted)" }}>Loading photos…</p>}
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
                                <th style={thStyle}>Path / Title</th>
                                <th style={thStyle}>Captured</th>
                                <th style={thStyle}>Camera / Size</th>
                                <th style={thStyle}>Files</th>
                                <th style={thStyle}>Provenance / Signals</th>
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
                                    <td style={tdStyle}>
                                        {photo.title && (
                                            <div
                                                style={{
                                                    fontWeight: 600,
                                                    marginBottom: "2px",
                                                }}
                                            >
                                                {photo.title}
                                            </div>
                                        )}
                                        <div
                                            style={{
                                                ...monoStyle,
                                                color: photo.title
                                                    ? "#64748b"
                                                    : "#0f172a",
                                                overflowWrap: "anywhere",
                                            }}
                                        >
                                            {photo.primary_rel_path ?? (
                                                <span style={{ color: "#94a3b8" }}>
                                                    No files
                                                </span>
                                            )}
                                        </div>
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            fontSize: "12.5px",
                                            color: "var(--text-secondary)",
                                            whiteSpace: "nowrap",
                                        }}
                                    >
                                        {photo.captured_at
                                            ? formatTimestamp(photo.captured_at)
                                            : "—"}
                                    </td>
                                    <td style={{ ...tdStyle, fontSize: "12.5px" }}>
                                        <div>
                                            {photo.camera_model ??
                                                photo.camera_make ??
                                                "—"}
                                        </div>
                                        {photo.width && photo.height && (
                                            <div
                                                style={{
                                                    ...monoStyle,
                                                    fontSize: "11.5px",
                                                    color: "var(--text-muted)",
                                                }}
                                            >
                                                {photo.width}×{photo.height}
                                            </div>
                                        )}
                                    </td>
                                    <td style={tdStyle}>
                                        <strong>{photo.file_count}</strong>{" "}
                                        <span
                                            style={{
                                                color: "var(--text-muted)",
                                                fontSize: "12px",
                                            }}
                                        >
                                            ({photo.present_file_count} present)
                                        </span>
                                    </td>
                                    <td style={tdStyle}>
                                        <div
                                            style={{
                                                display: "flex",
                                                flexWrap: "wrap",
                                                gap: "5px",
                                            }}
                                        >
                                            {photo.has_gps && (
                                                <StatusBadge
                                                    value="exif"
                                                    label="GPS"
                                                />
                                            )}
                                            {photo.has_metadata_conflicts && (
                                                <StatusBadge
                                                    value="file_modified"
                                                    label="Metadata conflict"
                                                />
                                            )}
                                            {photo.has_duplicates && (
                                                <StatusBadge
                                                    value="version_created"
                                                    label="Duplicates"
                                                />
                                            )}
                                            {!photo.has_duplicates &&
                                                photo.file_count > 1 && (
                                                    <StatusBadge
                                                        value="classified"
                                                        label="Multi-file"
                                                    />
                                                )}
                                            {photo.source_count > 0 && (
                                                <StatusBadge
                                                    value="file_moved"
                                                    label={`Derived (${photo.source_count})`}
                                                />
                                            )}
                                            {photo.derivative_count > 0 && (
                                                <StatusBadge
                                                    value="classified"
                                                    label={`${photo.derivative_count} deriv.`}
                                                />
                                            )}
                                            {photo.has_hash_conflict && (
                                                <StatusBadge
                                                    value="hash_conflict"
                                                    label="Hash conflict"
                                                />
                                            )}
                                        </div>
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
    const [reloadTick, setReloadTick] = useState(0);

    // Manual metadata override editor state (active only on live catalog dataset)
    const [editField, setEditField] = useState("title");
    const [editValue, setEditValue] = useState("");
    const [editNote, setEditNote] = useState("");
    const [savingOverride, setSavingOverride] = useState(false);
    const [overrideError, setOverrideError] = useState<string | null>(null);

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
    }, [dataset, photoId, reloadTick]);

    const handleSaveOverride = useCallback(
        async (event: React.FormEvent) => {
            event.preventDefault();
            if (!editValue.trim()) {
                return;
            }
            setSavingOverride(true);
            setOverrideError(null);
            try {
                await setManualPhotoMetadata(photoId, {
                    field_name: editField,
                    value: editValue.trim(),
                    note: editNote.trim() || undefined,
                });
                setEditValue("");
                setEditNote("");
                setReloadTick((t) => t + 1);
            } catch (err: unknown) {
                setOverrideError(
                    err instanceof Error
                        ? err.message
                        : "Could not save manual metadata override.",
                );
            } finally {
                setSavingOverride(false);
            }
        },
        [photoId, editField, editValue, editNote],
    );

    const handleRevertOverride = useCallback(
        async (fieldName: string) => {
            setOverrideError(null);
            try {
                await revertManualPhotoMetadata(photoId, fieldName);
                setReloadTick((t) => t + 1);
            } catch (err: unknown) {
                setOverrideError(
                    err instanceof Error
                        ? err.message
                        : `Could not revert override for ${fieldName}.`,
                );
            }
        },
        [photoId],
    );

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
        return <p style={{ color: "var(--text-muted)" }}>Loading Photo #{photoId}…</p>;
    }

    const {
        photo,
        summary_notes,
        canonical_metadata,
        metadata_observations = [],
        files,
        derivations,
        promoted_findings,
        hash_conflicts,
        events,
    } = data;

    const canEditManual = data.dataset === "catalog";
    const selectedFieldMeta =
        MANUAL_FIELD_OPTIONS.find((f) => f.value === editField) ??
        MANUAL_FIELD_OPTIONS[0];

    const canonicalRows = buildCanonicalDisplayRows(canonical_metadata ?? null);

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
                        {canonical_metadata?.title
                            ? ` — ${canonical_metadata.title}`
                            : ""}
                    </h2>
                    <div style={{ fontSize: "12.5px", color: "var(--text-muted)" }}>
                        Created {formatTimestamp(photo.created_at)} · Updated{" "}
                        {formatTimestamp(photo.updated_at)}
                    </div>
                </div>

                <div
                    style={{
                        background: "var(--bg-subtle)",
                        border: "1px solid var(--border)",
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
                            color: "var(--text-muted)",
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

            {/* Phase 3: Canonical Effective Metadata & Provenance */}
            <section style={cardStyle}>
                <div
                    style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "10px",
                        flexWrap: "wrap",
                        marginBottom: "14px",
                    }}
                >
                    <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                        <h3 style={{ margin: 0, fontSize: "16px" }}>
                            Canonical Effective Metadata
                        </h3>
                        {canonical_metadata?.has_conflicts && (
                            <StatusBadge
                                value="file_modified"
                                label="Competing observations detected"
                            />
                        )}
                    </div>
                    {canonical_metadata?.reconciled_at && (
                        <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                            Reconciled {formatTimestamp(canonical_metadata.reconciled_at)}
                        </span>
                    )}
                </div>

                {canonicalRows.length === 0 ? (
                    <p style={{ margin: 0, color: "var(--text-muted)", fontSize: "13.5px" }}>
                        No metadata observations recorded yet. Rescan the folder to
                        extract EXIF, XMP, and filesystem metadata.
                    </p>
                ) : (
                    <dl
                        style={{
                            display: "grid",
                            gridTemplateColumns: "max-content 1fr",
                            gap: "10px 20px",
                            margin: 0,
                            fontSize: "13.5px",
                        }}
                    >
                        {canonicalRows.map((row) => {
                            const competingObs = row.provenance?.has_conflict
                                ? metadata_observations.filter(
                                      (o) =>
                                          o.field_name === row.field &&
                                          o.superseded_at === null &&
                                          o.source_type !== "filesystem" &&
                                          o.source_type !== "manual",
                                  )
                                : [];

                            return (
                                <div
                                    key={row.field}
                                    style={{ display: "contents" }}
                                >
                                    <dt style={{ color: "var(--text-muted)" }}>{row.label}</dt>
                                    <dd
                                        style={{
                                            margin: 0,
                                            display: "flex",
                                            flexDirection: "column",
                                            gap: "6px",
                                        }}
                                    >
                                        <div
                                            style={{
                                                display: "flex",
                                                alignItems: "center",
                                                gap: "8px",
                                                flexWrap: "wrap",
                                            }}
                                        >
                                            <span style={row.mono ? monoStyle : undefined}>
                                                {row.displayValue}
                                            </span>
                                            {row.provenance && (
                                                <StatusBadge
                                                    value={row.provenance.source_type}
                                                />
                                            )}
                                            {row.provenance?.has_conflict && (
                                                <StatusBadge
                                                    value="file_modified"
                                                    label={`${row.provenance.distinct_extracted_values} competing`}
                                                />
                                            )}
                                            {canEditManual &&
                                                row.provenance?.source_type ===
                                                    "manual" && (
                                                    <button
                                                        type="button"
                                                        onClick={() =>
                                                            void handleRevertOverride(
                                                                row.field,
                                                            )
                                                        }
                                                        style={{
                                                            ...buttonStyle,
                                                            padding: "2px 8px",
                                                            fontSize: "11.5px",
                                                        }}
                                                    >
                                                        Revert override
                                                    </button>
                                                )}
                                        </div>

                                        {competingObs.length > 1 && (
                                            <div
                                                style={{
                                                    padding: "8px 10px",
                                                    borderRadius: "6px",
                                                    background: "var(--warn-bg)",
                                                    border: "1px solid var(--warn-border)",
                                                    fontSize: "12px",
                                                    color: "var(--warn-fg)",
                                                    display: "flex",
                                                    flexDirection: "column",
                                                    gap: "4px",
                                                }}
                                            >
                                                <strong style={{ fontSize: "11.5px" }}>
                                                    Why competing:
                                                </strong>
                                                {competingObs.map((co) => {
                                                    const ev =
                                                        co.evidence &&
                                                        typeof co.evidence === "object"
                                                            ? (co.evidence as Record<
                                                                  string,
                                                                  unknown
                                                              >)
                                                            : null;
                                                    const hint =
                                                        (ev?.property as string) ||
                                                        (ev?.tag as string) ||
                                                        (ev?.sidecar as string) ||
                                                        null;
                                                    return (
                                                        <div
                                                            key={co.id}
                                                            style={{
                                                                display: "flex",
                                                                alignItems: "center",
                                                                gap: "6px",
                                                                flexWrap: "wrap",
                                                            }}
                                                        >
                                                            <StatusBadge
                                                                value={co.source_type}
                                                            />
                                                            <code style={monoStyle}>
                                                                {co.value_text}
                                                            </code>
                                                            {hint && (
                                                                <span
                                                                    style={{
                                                                        color: "var(--warn-fg)",
                                                                    }}
                                                                >
                                                                    ({hint})
                                                                </span>
                                                            )}
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        )}
                                    </dd>
                                </div>
                            );
                        })}
                    </dl>
                )}

                {canEditManual && (
                    <form
                        onSubmit={(e) => void handleSaveOverride(e)}
                        style={{
                            marginTop: "18px",
                            paddingTop: "16px",
                            borderTop: "1px solid var(--border)",
                            display: "flex",
                            flexDirection: "column",
                            gap: "10px",
                        }}
                    >
                        <div
                            style={{
                                fontSize: "12px",
                                fontWeight: 700,
                                textTransform: "uppercase",
                                letterSpacing: "0.05em",
                                color: "var(--text-muted)",
                            }}
                        >
                            Manual Catalog Override (Precedence: manual &gt; xmp &gt;
                            exif &gt; filesystem — reversible)
                        </div>
                        {overrideError && <ErrorBanner message={overrideError} />}
                        <div
                            style={{
                                display: "flex",
                                gap: "8px",
                                flexWrap: "wrap",
                                alignItems: "center",
                            }}
                        >
                            <select
                                aria-label="Metadata field to override"
                                value={editField}
                                onChange={(e) => setEditField(e.target.value)}
                                style={inputStyle}
                            >
                                {MANUAL_FIELD_OPTIONS.map((opt) => (
                                    <option key={opt.value} value={opt.value}>
                                        {opt.label}
                                    </option>
                                ))}
                            </select>

                            <input
                                type="text"
                                placeholder={selectedFieldMeta.placeholder}
                                value={editValue}
                                onChange={(e) => setEditValue(e.target.value)}
                                style={{
                                    ...inputStyle,
                                    minWidth: "220px",
                                    flex: "1 1 220px",
                                }}
                            />

                            <input
                                type="text"
                                placeholder="Optional note"
                                value={editNote}
                                onChange={(e) => setEditNote(e.target.value)}
                                style={{ ...inputStyle, minWidth: "160px" }}
                            />

                            <button
                                type="submit"
                                disabled={savingOverride || !editValue.trim()}
                                style={{
                                    ...buttonStyle,
                                    background: "#2563eb",
                                    color: "#ffffff",
                                    borderColor: "#1d4ed8",
                                    opacity:
                                        savingOverride || !editValue.trim()
                                            ? 0.6
                                            : 1,
                                }}
                            >
                                {savingOverride ? "Saving…" : "Save Override"}
                            </button>
                        </div>
                    </form>
                )}
            </section>

            {/* Phase 3: Immutable Metadata Observations Log */}
            {metadata_observations.length > 0 && (
                <section>
                    <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                        Metadata Observations &amp; Provenance History (
                        {metadata_observations.length})
                    </h3>
                    <div style={tableCardStyle}>
                        <table style={tableStyle}>
                            <thead>
                                <tr>
                                    <th style={thStyle}>Field</th>
                                    <th style={thStyle}>Source</th>
                                    <th style={thStyle}>Observed Value</th>
                                    <th style={thStyle}>Origin / Version</th>
                                    <th style={thStyle}>Status</th>
                                    <th style={thStyle}>Observed</th>
                                </tr>
                            </thead>
                            <tbody>
                                {metadata_observations.map((obs) => {
                                    const winningId =
                                        canonical_metadata?.provenance?.[
                                            obs.field_name
                                        ]?.observation_id;
                                    const isWinner =
                                        obs.superseded_at === null &&
                                        winningId === obs.id;
                                    return (
                                        <tr
                                            key={obs.id}
                                            style={{
                                                opacity: obs.superseded_at ? 0.6 : 1,
                                            }}
                                        >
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
                                                <div
                                                    style={{
                                                        display: "flex",
                                                        flexDirection: "column",
                                                        gap: "4px",
                                                    }}
                                                >
                                                    {obs.file_version_id !== null &&
                                                        obs.file_version_id !==
                                                            undefined && (
                                                            <div>
                                                                <EntityLink
                                                                    label={`Version #${obs.file_version_id}`}
                                                                    tone="purple"
                                                                    onClick={() =>
                                                                        onNavigate(
                                                                            "file-versions",
                                                                            obs.file_version_id!,
                                                                        )
                                                                    }
                                                                />
                                                            </div>
                                                        )}
                                                    {obs.evidence && (
                                                        <span
                                                            style={{
                                                                ...monoStyle,
                                                                fontSize: "11.5px",
                                                                color: "var(--text-muted)",
                                                            }}
                                                        >
                                                            {typeof obs.evidence ===
                                                            "string"
                                                                ? obs.evidence
                                                                : JSON.stringify(
                                                                      obs.evidence,
                                                                  )}
                                                        </span>
                                                    )}
                                                </div>
                                            </td>
                                            <td style={tdStyle}>
                                                {obs.superseded_at ? (
                                                    <StatusBadge
                                                        value="cancelled"
                                                        label="Superseded"
                                                    />
                                                ) : isWinner ? (
                                                    <StatusBadge
                                                        value="active"
                                                        label="Canonical"
                                                    />
                                                ) : (
                                                    <StatusBadge
                                                        value="excluded"
                                                        label="Retained"
                                                    />
                                                )}
                                            </td>
                                            <td
                                                style={{
                                                    ...tdStyle,
                                                    fontSize: "12px",
                                                    color: "var(--text-muted)",
                                                    whiteSpace: "nowrap",
                                                }}
                                            >
                                                {formatTimestamp(obs.observed_at)}
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                </section>
            )}

            {hash_conflicts.length > 0 && (
                <section
                    style={{
                        ...cardStyle,
                        background: "var(--err-bg)",
                        borderColor: "var(--err-border)",
                    }}
                >
                    <h3 style={{ margin: "0 0 10px", fontSize: "15px", color: "var(--err-fg)" }}>
                        Hash Conflict Flagged (Human Review Required)
                    </h3>
                    <p style={{ margin: "0 0 12px", fontSize: "13.5px", color: "#7f1d1d" }}>
                        This Photo shares an exact SHA-256 byte hash with one or more
                        distinct Photos. Per catalogue safety rules, conflicting Photos are not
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
                                    background: "var(--bg-surface)",
                                    border: "1px solid var(--err-border)",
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
                        <p style={{ margin: 0, color: "var(--text-muted)", fontSize: "13.5px" }}>
                            This Photo is not derived from any parent Photo.
                        </p>
                    ) : (
                        <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                            {derivations.sources.map((src) => (
                                <div
                                    key={src.id}
                                    style={{
                                        border: "1px solid var(--border)",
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
                                                color: "var(--text-secondary)",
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
                        <p style={{ margin: 0, color: "var(--text-muted)", fontSize: "13.5px" }}>
                            No derived Photos reference this Photo as a source.
                        </p>
                    ) : (
                        <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                            {derivations.derivatives.map((der) => (
                                <div
                                    key={der.id}
                                    style={{
                                        border: "1px solid var(--border)",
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
                                                color: "var(--text-secondary)",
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

function buildCanonicalDisplayRows(meta: CanonicalPhotoMetadata | null) {
    if (!meta) {
        return [];
    }
    const rows: Array<{
        field: string;
        label: string;
        displayValue: string;
        mono?: boolean;
        provenance?: CanonicalPhotoMetadata["provenance"][string];
    }> = [];

    const p = meta.provenance ?? {};

    if (meta.title) {
        rows.push({ field: "title", label: "Title", displayValue: meta.title, provenance: p.title });
    }
    if (meta.description) {
        rows.push({
            field: "description",
            label: "Description",
            displayValue: meta.description,
            provenance: p.description,
        });
    }
    if (meta.captured_at) {
        rows.push({
            field: "captured_at",
            label: "Captured",
            displayValue: formatTimestamp(meta.captured_at),
            mono: true,
            provenance: p.captured_at,
        });
    }
    if (meta.camera_make) {
        rows.push({
            field: "camera_make",
            label: "Camera Make",
            displayValue: meta.camera_make,
            provenance: p.camera_make,
        });
    }
    if (meta.camera_model) {
        rows.push({
            field: "camera_model",
            label: "Camera Model",
            displayValue: meta.camera_model,
            provenance: p.camera_model,
        });
    }
    if (meta.lens_model) {
        rows.push({
            field: "lens_model",
            label: "Lens",
            displayValue: meta.lens_model,
            provenance: p.lens_model,
        });
    }
    if (meta.focal_length_mm !== null) {
        rows.push({
            field: "focal_length_mm",
            label: "Focal Length",
            displayValue: `${meta.focal_length_mm} mm`,
            mono: true,
            provenance: p.focal_length_mm,
        });
    }
    if (meta.aperture_fnumber !== null) {
        rows.push({
            field: "aperture_fnumber",
            label: "Aperture",
            displayValue: `f/${meta.aperture_fnumber}`,
            mono: true,
            provenance: p.aperture_fnumber,
        });
    }
    if (meta.exposure_time) {
        rows.push({
            field: "exposure_time",
            label: "Shutter Speed",
            displayValue: `${meta.exposure_time} s`,
            mono: true,
            provenance: p.exposure_time,
        });
    }
    if (meta.iso !== null) {
        rows.push({
            field: "iso",
            label: "ISO",
            displayValue: `ISO ${meta.iso}`,
            mono: true,
            provenance: p.iso,
        });
    }
    if (meta.width !== null && meta.height !== null) {
        rows.push({
            field: "width",
            label: "Dimensions",
            displayValue: `${meta.width} × ${meta.height} px`,
            mono: true,
            provenance: p.width ?? p.height,
        });
    }
    if (meta.orientation !== null) {
        rows.push({
            field: "orientation",
            label: "Orientation",
            displayValue: String(meta.orientation),
            mono: true,
            provenance: p.orientation,
        });
    }
    if (meta.gps_latitude !== null && meta.gps_longitude !== null) {
        const alt =
            meta.gps_altitude_m !== null ? ` (${meta.gps_altitude_m} m)` : "";
        rows.push({
            field: "gps_latitude",
            label: "GPS Coordinates",
            displayValue: `${meta.gps_latitude.toFixed(6)}, ${meta.gps_longitude.toFixed(6)}${alt}`,
            mono: true,
            provenance: p.gps_latitude ?? p.gps_longitude,
        });
    }
    if (meta.rating !== null) {
        rows.push({
            field: "rating",
            label: "Rating",
            displayValue: `${"★".repeat(meta.rating)}${"☆".repeat(Math.max(0, 5 - meta.rating))} (${meta.rating}/5)`,
            provenance: p.rating,
        });
    }
    if (meta.keywords && meta.keywords.length > 0) {
        rows.push({
            field: "keywords",
            label: "Keywords",
            displayValue: meta.keywords.join(", "),
            provenance: p.keywords,
        });
    }

    return rows;
}
