import { useCallback, useEffect, useState } from "react";

import {
    analyzePreservation,
    approvePreservationOperation,
    executePreservationOperation,
    getPreservationOperations,
    getPreservationPhotos,
    getPreservationSummary,
    getQuarantineItems,
    recommendMarkDeleted,
    rejectPreservationOperation,
    requestQuarantineRestore,
    setScanRootRole,
    swapDuplicateOperation,
    type ExecuteOperationResponse,
    type PreservationOperation,
    type PreservationPhotoItem,
    type PreservationSummary,
    type QuarantineItem,
} from "../api/preservation";
import {
    buttonStyle,
    cardStyle,
    EmptyState,
    ErrorBanner,
    formatBytes,
    formatTimestamp,
    inputStyle,
    JsonBlock,
    monoStyle,
    shortHash,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
} from "./inspector/shared";

type PreservationTab = "operations" | "photos" | "roots" | "quarantine";

type OpColKey = "op" | "type" | "status" | "reason" | "paths" | "actions";

const DEFAULT_OP_COL_WIDTHS: Record<OpColKey, number> = {
    op: 56,
    type: 124,
    status: 108,
    reason: 220,
    paths: 480,
    actions: 176,
};

const MIN_OP_COL_WIDTHS: Record<OpColKey, number> = {
    op: 48,
    type: 90,
    status: 84,
    reason: 120,
    paths: 200,
    actions: 130,
};

function shortenPath(
    fullPath: string | null | undefined,
    sourceRoot: string | null | undefined,
): string {
    if (!fullPath) {
        return "";
    }
    if (sourceRoot) {
        const prefix = sourceRoot.endsWith("/") ? sourceRoot : `${sourceRoot}/`;
        if (fullPath.startsWith(prefix)) {
            return fullPath.slice(prefix.length);
        }
    }
    return fullPath;
}

function Preservation() {
    const [tab, setTab] = useState<PreservationTab>("operations");
    const [summary, setSummary] = useState<PreservationSummary | null>(null);
    const [operations, setOperations] = useState<PreservationOperation[]>([]);
    const [opStatusFilter, setOpStatusFilter] = useState("");
    const [photos, setPhotos] = useState<PreservationPhotoItem[]>([]);
    const [photoStateFilter, setPhotoStateFilter] = useState("");
    const [quarantineItems, setQuarantineItems] = useState<QuarantineItem[]>([]);
    const [error, setError] = useState<string | null>(null);
    const [banner, setBanner] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [dryRunResult, setDryRunResult] =
        useState<ExecuteOperationResponse | null>(null);
    const [reloadTick, setReloadTick] = useState(0);
    const [opColWidths, setOpColWidths] = useState<Record<OpColKey, number>>(
        DEFAULT_OP_COL_WIDTHS,
    );

    const startColumnResize = useCallback(
        (col: OpColKey, event: React.MouseEvent) => {
            event.preventDefault();
            const startX = event.clientX;
            const startWidth = opColWidths[col];
            const minWidth = MIN_OP_COL_WIDTHS[col];

            const onMouseMove = (moveEvent: MouseEvent) => {
                const delta = moveEvent.clientX - startX;
                const nextWidth = Math.max(minWidth, Math.round(startWidth + delta));
                setOpColWidths((prev) =>
                    prev[col] === nextWidth ? prev : { ...prev, [col]: nextWidth },
                );
            };
            const onMouseUp = () => {
                window.removeEventListener("mousemove", onMouseMove);
                window.removeEventListener("mouseup", onMouseUp);
                document.body.style.cursor = "";
                document.body.style.userSelect = "";
            };

            document.body.style.cursor = "col-resize";
            document.body.style.userSelect = "none";
            window.addEventListener("mousemove", onMouseMove);
            window.addEventListener("mouseup", onMouseUp);
        },
        [opColWidths],
    );

    const refresh = useCallback(() => {
        setReloadTick((t) => t + 1);
    }, []);

    useEffect(() => {
        let active = true;
        Promise.all([
            getPreservationSummary(),
            getPreservationOperations(opStatusFilter || undefined),
            getPreservationPhotos(photoStateFilter || undefined),
            getQuarantineItems(),
        ])
            .then(([sumRes, opsRes, photosRes, qRes]) => {
                if (!active) {
                    return;
                }
                setError(null);
                setSummary(sumRes);
                setOperations(opsRes.operations);
                setPhotos(photosRes.photos);
                setQuarantineItems(qRes.items);
            })
            .catch((err: unknown) => {
                if (!active) {
                    return;
                }
                setError(
                    err instanceof Error
                        ? err.message
                        : "Could not load preservation state.",
                );
            });
        return () => {
            active = false;
        };
    }, [opStatusFilter, photoStateFilter, reloadTick]);

    const handleAnalyze = async () => {
        setBusy(true);
        setError(null);
        setBanner(null);
        try {
            const res = await analyzePreservation();
            setBanner(
                res.created_count > 0
                    ? `Analysis complete: created ${res.created_count} new recommendation(s) for review.`
                    : "Analysis complete: no new preservation recommendations needed.",
            );
            refresh();
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Analysis failed.");
        } finally {
            setBusy(false);
        }
    };

    const handleApprove = async (opId: number) => {
        setError(null);
        setDryRunResult(null);
        try {
            await approvePreservationOperation(opId);
            setBanner(`Operation #${opId} approved. Run Dry Run before executing.`);
            refresh();
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Approval failed.");
        }
    };

    const handleReject = async (opId: number) => {
        setError(null);
        setDryRunResult(null);
        try {
            await rejectPreservationOperation(opId);
            setBanner(`Operation #${opId} rejected.`);
            refresh();
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Rejection failed.");
        }
    };

    const handleSwapDuplicate = async (opId: number) => {
        setError(null);
        setDryRunResult(null);
        try {
            await swapDuplicateOperation(opId);
            setBanner(
                `Swapped kept and quarantine-candidate paths on operation #${opId}.`,
            );
            refresh();
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Swap failed.");
        }
    };

    const handleExecute = async (op: PreservationOperation, dryRun: boolean) => {
        if (
            !dryRun &&
            !window.confirm(
                `Execute approved ${op.operation_type} operation #${op.id} with SHA-256 verification?\n\nSource: ${op.source_path ?? "catalogue only"}\nTarget: ${op.target_path ?? "configured quarantine"}`,
            )
        ) {
            return;
        }
        setBusy(true);
        setError(null);
        setBanner(null);
        try {
            const res = await executePreservationOperation(op.id, {
                dry_run: dryRun,
                confirm: !dryRun,
            });
            setDryRunResult(res);
            if (!dryRun && res.verified) {
                setBanner(`Operation #${op.id} executed and SHA-256 verified.`);
                refresh();
            }
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Execution failed.");
        } finally {
            setBusy(false);
        }
    };

    const handleToggleRole = async (
        rootId: number,
        nextRole: "canonical" | "external",
    ) => {
        setError(null);
        try {
            await setScanRootRole(rootId, nextRole);
            setBanner(`Updated ScanRoot #${rootId} role to '${nextRole}'.`);
            refresh();
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Could not update root role.");
        }
    };

    const handleMarkDeleted = async (photoId: number) => {
        setError(null);
        try {
            const op = await recommendMarkDeleted(photoId);
            setBanner(
                `Created mark_deleted recommendation #${op.id} for Photo #${photoId}. Approve it in Operations to record its deleted fingerprint.`,
            );
            setTab("operations");
            refresh();
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Could not recommend deletion mark.");
        }
    };

    const handleRequestRestore = async (itemId: number) => {
        setError(null);
        try {
            const op = await requestQuarantineRestore(itemId);
            setBanner(
                `Created restore recommendation #${op.id} for Quarantine #${itemId}. Approve & execute in Operations.`,
            );
            setTab("operations");
            refresh();
        } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Could not create restore recommendation.");
        }
    };

    return (
        <section>
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "16px",
                    marginBottom: "22px",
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
                        <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                            Preservation
                        </h1>
                        <StatusBadge value="classified" label="Stage 4" />
                        <StatusBadge value="active" label="Approval-Gated" />
                    </div>
                    <p style={{ marginTop: "8px", color: "#64748b", fontSize: "14.5px" }}>
                        Maximum number of pictures on the NAS first — compare canonical
                        vs. external sources, review recommendations, quarantine safely,
                        and restore with SHA-256 verification.
                    </p>
                </div>

                <button
                    type="button"
                    onClick={() => void handleAnalyze()}
                    disabled={busy}
                    style={{
                        ...buttonStyle,
                        background: "#2563eb",
                        color: "#ffffff",
                        borderColor: "#1d4ed8",
                        padding: "9px 16px",
                    }}
                >
                    {busy ? "Analyzing…" : "Analyze & Recommend"}
                </button>
            </div>

            {error && <ErrorBanner message={error} />}

            {banner && (
                <div
                    style={{
                        ...cardStyle,
                        padding: "12px 16px",
                        marginBottom: "18px",
                        background: "#ecfdf5",
                        borderColor: "#a7f3d0",
                        color: "#065f46",
                        fontSize: "13.5px",
                    }}
                >
                    {banner}
                </div>
            )}

            {summary && (
                <>
                    <div
                        style={{
                            display: "grid",
                            gridTemplateColumns:
                                "repeat(auto-fit, minmax(150px, 1fr))",
                            gap: "12px",
                            marginBottom: "20px",
                        }}
                    >
                        {(
                            [
                                ["preserved", "Preserved (NAS)", summary.counts.preserved, "#047857"],
                                ["new", "New (External)", summary.counts.new, "#1d4ed8"],
                                ["missing", "Missing", summary.counts.missing, "#b91c1c"],
                                ["quarantined", "Quarantined", summary.counts.quarantined, "#b45309"],
                                ["restorable", "Restorable", summary.counts.restorable, "#6d28d9"],
                                ["deleted", "Previously Deleted", summary.counts.deleted, "#475569"],
                            ] as const
                        ).map(([stateKey, label, count, color]) => (
                            <button
                                key={stateKey}
                                type="button"
                                className="bilder-inspector-tile"
                                onClick={() => {
                                    setPhotoStateFilter(stateKey);
                                    setTab("photos");
                                }}
                                style={{
                                    ...cardStyle,
                                    padding: "14px 16px",
                                    textAlign: "left",
                                    cursor: "pointer",
                                }}
                            >
                                <div style={{ fontSize: "12px", color: "#64748b", fontWeight: 600 }}>
                                    {label}
                                </div>
                                <div style={{ fontSize: "24px", fontWeight: 700, color, marginTop: "4px" }}>
                                    {count.toLocaleString()}
                                </div>
                            </button>
                        ))}
                    </div>

                    {summary.previously_deleted_reappearances.length > 0 && (
                        <div
                            style={{
                                ...cardStyle,
                                marginBottom: "18px",
                                background: "#fffbeb",
                                borderColor: "#fde68a",
                                color: "#78350f",
                                fontSize: "13.5px",
                            }}
                        >
                            <strong>
                                Previously-Deleted Reappearance Detected (
                                {summary.previously_deleted_reappearances.length}):
                            </strong>{" "}
                            Present file(s) match the SHA-256 fingerprint of a previously
                            deleted Photo and were excluded from automatic NAS re-import.
                        </div>
                    )}

                    <div
                        style={{
                            ...cardStyle,
                            padding: "11px 16px",
                            marginBottom: "18px",
                            background: "#f8fafc",
                            fontSize: "13px",
                            color: "#334155",
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            flexWrap: "wrap",
                            gap: "10px",
                        }}
                    >
                        <div>
                            <strong>Quarantine Storage:</strong>{" "}
                            {summary.quarantine.configured ? (
                                <>
                                    <code style={monoStyle}>
                                        {summary.quarantine.path}
                                    </code>{" "}
                                    (
                                    {summary.quarantine.writable
                                        ? "writable"
                                        : "read-only"}
                                    )
                                </>
                            ) : (
                                "Not configured (dry-run analysis & approvals work; set BILDER_QUARANTINE_DIR to execute quarantine moves)."
                            )}
                        </div>
                        <div style={{ color: "#64748b" }}>
                            Workflow: Discover → Compare → Recommend → Approve → Quarantine
                            → Verify
                        </div>
                    </div>

                    <div
                        role="tablist"
                        style={{
                            display: "flex",
                            gap: "4px",
                            flexWrap: "wrap",
                            borderBottom: "1px solid #e2e8f0",
                            marginBottom: "20px",
                            paddingBottom: "8px",
                        }}
                    >
                        {(
                            [
                                [
                                    "operations",
                                    `Operations (${summary.operations.recommended} pending, ${summary.operations.approved} approved)`,
                                ],
                                ["photos", `Photos by State (${summary.counts.total_photos})`],
                                ["roots", `Scan Root Roles (${summary.scan_roots.length})`],
                                ["quarantine", `Quarantine (${quarantineItems.length})`],
                            ] as const
                        ).map(([id, label]) => (
                            <button
                                key={id}
                                role="tab"
                                type="button"
                                aria-selected={tab === id}
                                className={
                                    tab === id
                                        ? "bilder-inspector-tab is-active"
                                        : "bilder-inspector-tab"
                                }
                                onClick={() => setTab(id)}
                            >
                                {label}
                            </button>
                        ))}
                    </div>

                    {dryRunResult && dryRunResult.dry_run && (
                        <div
                            style={{
                                ...cardStyle,
                                marginBottom: "18px",
                                background: "#eff6ff",
                                borderColor: "#bfdbfe",
                            }}
                        >
                            <div
                                style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "center",
                                    marginBottom: "8px",
                                }}
                            >
                                <strong style={{ color: "#1e3a8a" }}>
                                    Dry-Run Verification Plan (Operation #
                                    {dryRunResult.operation.id} — no files modified)
                                </strong>
                                <button
                                    type="button"
                                    onClick={() => setDryRunResult(null)}
                                    style={{ ...buttonStyle, padding: "3px 8px", fontSize: "12px" }}
                                >
                                    Dismiss
                                </button>
                            </div>
                            <JsonBlock data={dryRunResult.plan} />
                        </div>
                    )}

                    {tab === "operations" && (
                        <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                            <div style={{ display: "flex", gap: "10px", alignItems: "center" }}>
                                <select
                                    aria-label="Filter operations by status"
                                    value={opStatusFilter}
                                    onChange={(e) => setOpStatusFilter(e.target.value)}
                                    style={inputStyle}
                                >
                                    <option value="">All statuses</option>
                                    <option value="recommended">recommended</option>
                                    <option value="approved">approved</option>
                                    <option value="verified">verified</option>
                                    <option value="rejected">rejected</option>
                                    <option value="failed">failed</option>
                                </select>
                                <span style={{ fontSize: "13px", color: "#64748b" }}>
                                    {operations.length} operation(s)
                                </span>
                            </div>

                            {operations.length === 0 ? (
                                <EmptyState message="No preservation operations recorded yet. Click 'Analyze & Recommend' to compare your catalogue." />
                            ) : (
                                <div style={tableCardStyle}>
                                    <table
                                        style={{
                                            ...tableStyle,
                                            tableLayout: "fixed",
                                            width: "max-content",
                                            minWidth: "100%",
                                        }}
                                    >
                                        <colgroup>
                                            <col style={{ width: `${opColWidths.op}px` }} />
                                            <col style={{ width: `${opColWidths.type}px` }} />
                                            <col style={{ width: `${opColWidths.status}px` }} />
                                            <col style={{ width: `${opColWidths.reason}px` }} />
                                            <col style={{ width: `${opColWidths.paths}px` }} />
                                            <col style={{ width: `${opColWidths.actions}px` }} />
                                        </colgroup>
                                        <thead>
                                            <tr>
                                                {(
                                                    [
                                                        ["op", "Op"],
                                                        ["type", "Type"],
                                                        ["status", "Status"],
                                                        ["reason", "Photo / Reason"],
                                                        ["paths", "Paths"],
                                                        ["actions", "Actions"],
                                                    ] as const
                                                ).map(([colKey, label]) => (
                                                    <th
                                                        key={colKey}
                                                        style={{
                                                            ...thStyle,
                                                            position: "relative",
                                                            overflow: "hidden",
                                                            textOverflow: "ellipsis",
                                                        }}
                                                    >
                                                        {label}
                                                        <span
                                                            role="separator"
                                                            aria-orientation="vertical"
                                                            aria-label={`Resize ${label} column`}
                                                            title="Drag to resize column"
                                                            onMouseDown={(e) =>
                                                                startColumnResize(colKey, e)
                                                            }
                                                            style={{
                                                                position: "absolute",
                                                                top: 0,
                                                                right: 0,
                                                                width: "7px",
                                                                height: "100%",
                                                                cursor: "col-resize",
                                                                borderRight:
                                                                    "2px solid #e2e8f0",
                                                            }}
                                                        />
                                                    </th>
                                                ))}
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {operations.map((op) => (
                                                <tr key={op.id}>
                                                    <td style={{ ...tdStyle, ...monoStyle }}>
                                                        #{op.id}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <StatusBadge value={op.operation_type} />
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <StatusBadge
                                                            value={
                                                                op.status === "verified"
                                                                    ? "completed"
                                                                    : op.status === "recommended"
                                                                      ? "current"
                                                                      : op.status === "approved"
                                                                        ? "classified"
                                                                        : op.status
                                                            }
                                                            label={op.status}
                                                        />
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <div style={{ marginBottom: "4px" }}>
                                                            <a
                                                                href={`#/database/photos/${op.photo_id}`}
                                                                style={{
                                                                    color: "#1d4ed8",
                                                                    fontWeight: 600,
                                                                    textDecoration: "none",
                                                                }}
                                                            >
                                                                Photo #{op.photo_id}
                                                            </a>
                                                            {op.file_id && (
                                                                <>
                                                                    {" · "}
                                                                    <a
                                                                        href={`#/database/files/${op.file_id}`}
                                                                        style={{
                                                                            color: "#475569",
                                                                            textDecoration: "none",
                                                                        }}
                                                                    >
                                                                        File #{op.file_id}
                                                                    </a>
                                                                </>
                                                            )}
                                                        </div>
                                                        <div style={{ fontSize: "12.5px", color: "#475569" }}>
                                                            {op.reason}
                                                        </div>
                                                    </td>
                                                    <td style={{ ...tdStyle, ...monoStyle, fontSize: "12px", overflowWrap: "anywhere" }}>
                                                        {op.operation_type === "quarantine_file" &&
                                                        op.details &&
                                                        typeof op.details.kept_path === "string" ? (
                                                            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                                                                <div>
                                                                    <span
                                                                        style={{
                                                                            display: "inline-block",
                                                                            padding: "1px 6px",
                                                                            borderRadius: "4px",
                                                                            background: "#ecfdf5",
                                                                            color: "#047857",
                                                                            border: "1px solid #a7f3d0",
                                                                            fontWeight: 700,
                                                                            marginRight: "6px",
                                                                        }}
                                                                    >
                                                                        Keep
                                                                    </span>
                                                                    <a
                                                                        href={`#/database/files/${String(op.details.kept_file_id)}`}
                                                                        title={op.details.kept_path}
                                                                        style={{ color: "#047857", textDecoration: "none" }}
                                                                    >
                                                                        {shortenPath(
                                                                            op.details.kept_path,
                                                                            summary.source_root_path,
                                                                        )}
                                                                    </a>
                                                                </div>
                                                                <div>
                                                                    <span
                                                                        style={{
                                                                            display: "inline-block",
                                                                            padding: "1px 6px",
                                                                            borderRadius: "4px",
                                                                            background: "#fffbeb",
                                                                            color: "#b45309",
                                                                            border: "1px solid #fde68a",
                                                                            fontWeight: 700,
                                                                            marginRight: "6px",
                                                                        }}
                                                                    >
                                                                        Quarantine
                                                                    </span>
                                                                    <span title={op.source_path ?? undefined}>
                                                                        {shortenPath(
                                                                            op.source_path,
                                                                            summary.source_root_path,
                                                                        )}
                                                                    </span>
                                                                </div>
                                                                {op.target_path && (
                                                                    <div style={{ color: "#64748b", fontSize: "11.5px" }}>
                                                                        Destination: {op.target_path}
                                                                    </div>
                                                                )}
                                                            </div>
                                                        ) : (
                                                            <>
                                                                {op.source_path && (
                                                                    <div title={op.source_path}>
                                                                        From:{" "}
                                                                        {shortenPath(
                                                                            op.source_path,
                                                                            summary.source_root_path,
                                                                        )}
                                                                    </div>
                                                                )}
                                                                {op.target_path && (
                                                                    <div title={op.target_path}>
                                                                        To:{" "}
                                                                        {shortenPath(
                                                                            op.target_path,
                                                                            summary.source_root_path,
                                                                        )}
                                                                    </div>
                                                                )}
                                                            </>
                                                        )}
                                                        {op.sha256_after && (
                                                            <div style={{ color: "#047857", marginTop: "4px" }}>
                                                                Verified: {shortHash(op.sha256_after)}
                                                            </div>
                                                        )}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                                                            {op.status === "recommended" && (
                                                                <>
                                                                    {op.operation_type === "quarantine_file" &&
                                                                        op.details &&
                                                                        op.details.kept_file_id !== undefined && (
                                                                            <button
                                                                                type="button"
                                                                                onClick={() =>
                                                                                    void handleSwapDuplicate(op.id)
                                                                                }
                                                                                style={{
                                                                                    ...buttonStyle,
                                                                                    background: "#eff6ff",
                                                                                    borderColor: "#bfdbfe",
                                                                                    color: "#1d4ed8",
                                                                                    padding: "4px 9px",
                                                                                    fontSize: "12px",
                                                                                }}
                                                                            >
                                                                                Swap Keep
                                                                            </button>
                                                                        )}
                                                                    <button
                                                                        type="button"
                                                                        onClick={() => void handleApprove(op.id)}
                                                                        style={{
                                                                            ...buttonStyle,
                                                                            background: "#ecfdf5",
                                                                            borderColor: "#a7f3d0",
                                                                            color: "#047857",
                                                                            padding: "4px 9px",
                                                                            fontSize: "12px",
                                                                        }}
                                                                    >
                                                                        Approve
                                                                    </button>
                                                                    <button
                                                                        type="button"
                                                                        onClick={() => void handleReject(op.id)}
                                                                        style={{
                                                                            ...buttonStyle,
                                                                            padding: "4px 9px",
                                                                            fontSize: "12px",
                                                                        }}
                                                                    >
                                                                        Reject
                                                                    </button>
                                                                </>
                                                            )}
                                                            {op.status === "approved" && (
                                                                <>
                                                                    <button
                                                                        type="button"
                                                                        onClick={() => void handleExecute(op, true)}
                                                                        style={{
                                                                            ...buttonStyle,
                                                                            padding: "4px 9px",
                                                                            fontSize: "12px",
                                                                        }}
                                                                    >
                                                                        Dry Run
                                                                    </button>
                                                                    <button
                                                                        type="button"
                                                                        onClick={() => void handleExecute(op, false)}
                                                                        style={{
                                                                            ...buttonStyle,
                                                                            background: "#2563eb",
                                                                            borderColor: "#1d4ed8",
                                                                            color: "#ffffff",
                                                                            padding: "4px 9px",
                                                                            fontSize: "12px",
                                                                        }}
                                                                    >
                                                                        Execute
                                                                    </button>
                                                                </>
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
                    )}

                    {tab === "photos" && (
                        <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
                            <div style={{ display: "flex", gap: "10px", alignItems: "center" }}>
                                <select
                                    aria-label="Filter by preservation state"
                                    value={photoStateFilter}
                                    onChange={(e) => setPhotoStateFilter(e.target.value)}
                                    style={inputStyle}
                                >
                                    <option value="">All preservation states</option>
                                    <option value="preserved">preserved</option>
                                    <option value="new">new</option>
                                    <option value="missing">missing</option>
                                    <option value="quarantined">quarantined</option>
                                    <option value="restorable">restorable</option>
                                    <option value="deleted">deleted</option>
                                </select>
                                <span style={{ fontSize: "13px", color: "#64748b" }}>
                                    {photos.length} photo(s)
                                </span>
                            </div>

                            {photos.length === 0 ? (
                                <EmptyState message="No Photos match this preservation state." />
                            ) : (
                                <div style={tableCardStyle}>
                                    <table style={tableStyle}>
                                        <thead>
                                            <tr>
                                                <th style={thStyle}>Photo</th>
                                                <th style={thStyle}>Preservation State</th>
                                                <th style={thStyle}>Primary Path</th>
                                                <th style={thStyle}>Canonical Copies</th>
                                                <th style={thStyle}>External Copies</th>
                                                <th style={thStyle}>Actions</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {photos.map((p) => (
                                                <tr key={p.photo_id}>
                                                    <td style={tdStyle}>
                                                        <a
                                                            href={`#/database/photos/${p.photo_id}`}
                                                            style={{
                                                                color: "#1d4ed8",
                                                                fontWeight: 600,
                                                                textDecoration: "none",
                                                            }}
                                                        >
                                                            Photo #{p.photo_id}
                                                        </a>
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <StatusBadge
                                                            value={
                                                                p.preservation_state === "preserved"
                                                                    ? "active"
                                                                    : p.preservation_state === "new"
                                                                      ? "classified"
                                                                      : p.preservation_state
                                                            }
                                                            label={p.preservation_state}
                                                        />
                                                    </td>
                                                    <td style={{ ...tdStyle, ...monoStyle, overflowWrap: "anywhere" }}>
                                                        {p.primary_rel_path ?? "—"}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        {p.canonical_present_count} present
                                                        {p.canonical_missing_count > 0
                                                            ? ` · ${p.canonical_missing_count} missing`
                                                            : ""}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        {p.external_present_count} present
                                                    </td>
                                                    <td style={tdStyle}>
                                                        {p.preservation_state === "missing" && (
                                                            <button
                                                                type="button"
                                                                onClick={() =>
                                                                    void handleMarkDeleted(p.photo_id)
                                                                }
                                                                style={{
                                                                    ...buttonStyle,
                                                                    padding: "4px 9px",
                                                                    fontSize: "12px",
                                                                }}
                                                            >
                                                                Mark Deleted
                                                            </button>
                                                        )}
                                                    </td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            )}
                        </div>
                    )}

                    {tab === "roots" && (
                        <div>
                            {summary.scan_roots.length === 0 ? (
                                <EmptyState message="No ScanRoots exist yet. Scan a folder under Browse first." />
                            ) : (
                                <div style={tableCardStyle}>
                                    <table style={tableStyle}>
                                        <thead>
                                            <tr>
                                                <th style={thStyle}>ScanRoot</th>
                                                <th style={thStyle}>Path</th>
                                                <th style={thStyle}>Role</th>
                                                <th style={thStyle}>Files</th>
                                                <th style={thStyle}>Switch Role</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {summary.scan_roots.map((root) => (
                                                <tr key={root.scan_root_id}>
                                                    <td style={tdStyle}>
                                                        <strong>
                                                            {root.label ?? `Root #${root.scan_root_id}`}
                                                        </strong>
                                                    </td>
                                                    <td style={{ ...tdStyle, ...monoStyle, overflowWrap: "anywhere" }}>
                                                        {root.path}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <StatusBadge
                                                            value={
                                                                root.role === "canonical"
                                                                    ? "active"
                                                                    : "current"
                                                            }
                                                            label={
                                                                root.role === "canonical"
                                                                    ? "Canonical (NAS)"
                                                                    : "External Source"
                                                            }
                                                        />
                                                    </td>
                                                    <td style={tdStyle}>
                                                        {root.present_files} present ·{" "}
                                                        {root.missing_files} missing
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <button
                                                            type="button"
                                                            onClick={() =>
                                                                void handleToggleRole(
                                                                    root.scan_root_id,
                                                                    root.role === "canonical"
                                                                        ? "external"
                                                                        : "canonical",
                                                                )
                                                            }
                                                            style={{
                                                                ...buttonStyle,
                                                                padding: "4px 10px",
                                                                fontSize: "12px",
                                                            }}
                                                        >
                                                            Set{" "}
                                                            {root.role === "canonical"
                                                                ? "External"
                                                                : "Canonical"}
                                                        </button>
                                                    </td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            )}
                        </div>
                    )}

                    {tab === "quarantine" && (
                        <div>
                            {quarantineItems.length === 0 ? (
                                <EmptyState message="No files have been quarantined. Duplicates are only quarantined after explicit approval." />
                            ) : (
                                <div style={tableCardStyle}>
                                    <table style={tableStyle}>
                                        <thead>
                                            <tr>
                                                <th style={thStyle}>Item</th>
                                                <th style={thStyle}>State</th>
                                                <th style={thStyle}>Original Path</th>
                                                <th style={thStyle}>Quarantine Path</th>
                                                <th style={thStyle}>Size / SHA-256</th>
                                                <th style={thStyle}>Quarantined</th>
                                                <th style={thStyle}>Action</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {quarantineItems.map((q) => (
                                                <tr key={q.id}>
                                                    <td style={{ ...tdStyle, ...monoStyle }}>
                                                        #{q.id}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <StatusBadge value={q.state} />
                                                    </td>
                                                    <td style={{ ...tdStyle, ...monoStyle, overflowWrap: "anywhere" }}>
                                                        {q.original_rel_path}
                                                    </td>
                                                    <td style={{ ...tdStyle, ...monoStyle, fontSize: "11.5px", overflowWrap: "anywhere" }}>
                                                        {q.quarantine_path}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        <div>{formatBytes(q.size_bytes)}</div>
                                                        <code style={{ ...monoStyle, fontSize: "11.5px", color: "#64748b" }}>
                                                            {shortHash(q.sha256)}
                                                        </code>
                                                    </td>
                                                    <td style={{ ...tdStyle, fontSize: "12px", color: "#64748b" }}>
                                                        {formatTimestamp(q.quarantined_at)}
                                                    </td>
                                                    <td style={tdStyle}>
                                                        {q.state === "quarantined" && (
                                                            <button
                                                                type="button"
                                                                onClick={() =>
                                                                    void handleRequestRestore(q.id)
                                                                }
                                                                style={{
                                                                    ...buttonStyle,
                                                                    padding: "4px 10px",
                                                                    fontSize: "12px",
                                                                }}
                                                            >
                                                                Recommend Restore
                                                            </button>
                                                        )}
                                                    </td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            )}
                        </div>
                    )}
                </>
            )}
        </section>
    );
}

export default Preservation;
