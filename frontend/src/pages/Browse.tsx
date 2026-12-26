import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
    cancelEstimate,
    cancelFolderScan,
    connectSource,
    getEstimateStatus,
    getScanJobStatus,
    getSourceFolders,
    getSourceStatus,
    startEstimate,
    startFolderScan,
    type EstimateJobStatus,
    type FolderEntry,
    type FolderEstimate,
    type FolderListing,
    type ScanJobStatus,
    type SourceStatus,
} from "../api/client";
import type { SectionId } from "../layouts/AppLayout";

interface BrowseProps {
    onNavigate?: (section: SectionId) => void;
}

function formatBytes(bytes: number): string {
    if (bytes <= 0) {
        return "0 B";
    }
    const units = ["B", "KB", "MB", "GB", "TB"];
    const exp = Math.min(
        Math.floor(Math.log(bytes) / Math.log(1024)),
        units.length - 1,
    );
    const value = bytes / 1024 ** exp;
    return `${value >= 100 || exp === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[exp]}`;
}

function formatDuration(seconds: number): string {
    if (seconds <= 0) {
        return "<1s";
    }
    if (seconds < 60) {
        return `~${seconds}s`;
    }
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    if (mins < 60) {
        return secs > 0 ? `~${mins}m ${secs}s` : `~${mins}m`;
    }
    const hours = Math.floor(mins / 60);
    const remMins = mins % 60;
    return remMins > 0 ? `~${hours}h ${remMins}m` : `~${hours}h`;
}

function Browse({ onNavigate }: BrowseProps) {
    const [status, setStatus] = useState<SourceStatus | null>(null);
    const [listing, setListing] = useState<FolderListing | null>(null);
    const [currentPath, setCurrentPath] = useState("");
    const [includeHidden, setIncludeHidden] = useState(false);
    const [selectedFolder, setSelectedFolder] = useState<FolderEntry | null>(
        null,
    );
    const [connecting, setConnecting] = useState(false);
    const [loadingFolders, setLoadingFolders] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const [estimateJob, setEstimateJob] = useState<EstimateJobStatus | null>(
        null,
    );
    const [scanJob, setScanJob] = useState<ScanJobStatus | null>(null);
    const prevScanStatusRef = useRef<string | null>(null);

    const loadLayer = useCallback(
        async (targetPath: string, showHidden: boolean) => {
            setLoadingFolders(true);
            setError(null);
            try {
                const response = await getSourceFolders(targetPath, showHidden);
                setStatus(response.source);
                setListing(response.listing);
                setCurrentPath(response.listing.rel_path);
                setSelectedFolder(null);
                getEstimateStatus(response.listing.rel_path)
                    .then((cachedEst) => {
                        setEstimateJob((prev) =>
                            prev?.status === "running" ? prev : cachedEst,
                        );
                    })
                    .catch(() => {
                        // Ignore cache lookup failures.
                    });
            } catch (err: unknown) {
                setError(
                    err instanceof Error
                        ? err.message
                        : "Could not list folders from source.",
                );
            } finally {
                setLoadingFolders(false);
            }
        },
        [],
    );

    const handleConnect = useCallback(async () => {
        setConnecting(true);
        setError(null);
        try {
            const nextStatus = await connectSource();
            setStatus(nextStatus);
            if (nextStatus.connected) {
                await loadLayer("", includeHidden);
            } else {
                setListing(null);
            }
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not verify source connection.",
            );
        } finally {
            setConnecting(false);
        }
    }, [includeHidden, loadLayer]);

    // Initial status + active background job check
    useEffect(() => {
        let active = true;
        Promise.all([
            getSourceStatus(),
            getEstimateStatus(""),
            getScanJobStatus(),
        ])
            .then(([initialStatus, initialEstimate, initialScan]) => {
                if (!active) {
                    return;
                }
                setStatus(initialStatus);
                setEstimateJob(initialEstimate);
                setScanJob(initialScan);
                if (initialStatus.connected) {
                    void loadLayer("", false);
                }
            })
            .catch((err: unknown) => {
                if (!active) {
                    return;
                }
                setError(
                    err instanceof Error
                        ? err.message
                        : "Could not load source configuration.",
                );
            });
        return () => {
            active = false;
        };
    }, [loadLayer]);

    // Poll estimate job while running
    useEffect(() => {
        if (estimateJob?.status !== "running") {
            return;
        }
        const timer = window.setInterval(() => {
            getEstimateStatus()
                .then(setEstimateJob)
                .catch(() => {
                    // Keep polling on transient dev reload hiccups.
                });
        }, 700);
        return () => window.clearInterval(timer);
    }, [estimateJob?.status]);

    // Poll scan job while running
    useEffect(() => {
        if (scanJob?.status !== "running") {
            return;
        }
        const timer = window.setInterval(() => {
            getScanJobStatus()
                .then(setScanJob)
                .catch(() => {
                    // Keep polling on transient dev reload hiccups.
                });
        }, 700);
        return () => window.clearInterval(timer);
    }, [scanJob?.status]);

    // Refresh folder badges automatically right when a scan completes
    useEffect(() => {
        const currentStatus = scanJob?.status ?? null;
        if (
            prevScanStatusRef.current === "running" &&
            currentStatus === "completed" &&
            status?.connected
        ) {
            void loadLayer(currentPath, includeHidden);
        }
        prevScanStatusRef.current = currentStatus;
    }, [scanJob?.status, status?.connected, currentPath, includeHidden, loadLayer]);

    const handleStartEstimate = async (targetPath: string) => {
        setError(null);
        try {
            const job = await startEstimate(targetPath, includeHidden);
            setEstimateJob(job);
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not start folder estimate.",
            );
        }
    };

    const handleCancelEstimate = async () => {
        try {
            const job = await cancelEstimate();
            setEstimateJob(job);
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not cancel estimate.",
            );
        }
    };

    const handleStartScan = async (targetPath: string) => {
        if (targetPath === "") {
            const rootEstimate =
                estimateJob?.status === "completed" &&
                estimateJob.result &&
                estimateJob.result.rel_path === ""
                    ? estimateJob.result
                    : null;

            if (!rootEstimate) {
                setError(
                    'Please run "Estimate Scan Time for All Folders" first before scanning the entire root.',
                );
                return;
            }

            const durationText = formatDuration(
                rootEstimate.estimated_hash_seconds,
            );
            const sizeText = formatBytes(rootEstimate.total_bytes);
            const filesText = rootEstimate.total_files.toLocaleString();

            const firstConfirm = window.confirm(
                `Scan the entire root?\n\n` +
                    `• Files: ${filesText}\n` +
                    `• Total size: ${sizeText}\n` +
                    `• Estimated scan time: ${durationText} (@ ${rootEstimate.assumed_mb_per_sec} MB/s)\n\n` +
                    `Continue?`,
            );
            if (!firstConfirm) {
                return;
            }

            if (rootEstimate.estimated_hash_seconds > 600) {
                const longConfirm = window.confirm(
                    `WARNING: This will take a long time!\n\n` +
                        `The estimated scan time for the entire root is ${durationText} (more than 10 minutes) for ${filesText} files (${sizeText}).\n\n` +
                        `Consider scanning individual year folders first. Are you sure you want to start scanning the entire root now?`,
                );
                if (!longConfirm) {
                    return;
                }
            }
        }
        setError(null);
        try {
            const job = await startFolderScan(targetPath, includeHidden);
            setScanJob(job);
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not start folder scan.",
            );
        }
    };

    const handleCancelScan = async () => {
        try {
            const job = await cancelFolderScan();
            setScanJob(job);
        } catch (err: unknown) {
            setError(
                err instanceof Error ? err.message : "Could not cancel scan.",
            );
        }
    };

    // Map estimated child stats by rel_path when the latest estimate matches currentPath
    const estimateByRelPath = useMemo(() => {
        const map = new Map<string, FolderEstimate>();
        if (
            estimateJob?.status === "completed" &&
            estimateJob.result &&
            estimateJob.result.rel_path === currentPath
        ) {
            for (const child of estimateJob.result.children) {
                map.set(child.rel_path, child);
            }
        }
        return map;
    }, [estimateJob, currentPath]);

    const breadcrumbs = currentPath ? currentPath.split("/") : [];
    const canScanFromUi = status?.source_type === "filesystem";
    const isEstimateRunning = estimateJob?.status === "running";
    const isScanRunning = scanJob?.status === "running";

    const selectedTargetHint =
        selectedFolder && status
            ? `${status.target.replace(/\/+$/, "")}/${selectedFolder.rel_path}`
            : null;

    const matchingEstimate =
        estimateJob?.status === "completed" &&
        estimateJob.result &&
        estimateJob.result.rel_path === currentPath
            ? estimateJob.result
            : null;

    const hasRootEstimate =
        estimateJob?.status === "completed" &&
        estimateJob.result !== null &&
        estimateJob.result.rel_path === "";

    const rootScanBlocked = currentPath === "" && !hasRootEstimate;
    const isCurrentFolderScanned = Boolean(listing?.current_scan);

    return (
        <section>
            <div style={{ marginBottom: "28px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    Browse
                </h1>
                <p style={{ marginTop: "8px", color: "var(--text-muted)" }}>
                    Verify connectivity to your photo source, estimate folder
                    counts and sizes without hashing, and run targeted read-only
                    scans into the SQLite catalogue.
                </p>
            </div>

            {/* Source connection card */}
            <section
                style={{
                    background: "var(--bg-surface)",
                    border: "1px solid var(--border)",
                    borderRadius: "10px",
                    padding: "24px",
                    marginBottom: "20px",
                }}
            >
                <div
                    style={{
                        display: "flex",
                        flexWrap: "wrap",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "12px",
                        marginBottom: "16px",
                    }}
                >
                    <div
                        style={{
                            display: "flex",
                            alignItems: "center",
                            gap: "10px",
                            flexWrap: "wrap",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "18px" }}>
                            {status?.name ?? "Source Connection"}
                        </h2>
                        {status && (
                            <>
                                <Badge
                                    label={status.source_type.toUpperCase()}
                                    background="var(--accent-soft)"
                                    color="var(--link)"
                                />
                                <Badge
                                    label="READ-ONLY"
                                    background="var(--bg-muted)"
                                    color="var(--text-secondary)"
                                />
                                <Badge
                                    label={
                                        status.connected
                                            ? "Connected"
                                            : status.configured
                                              ? "Not connected"
                                              : "Not configured"
                                    }
                                    background={
                                        status.connected
                                            ? "var(--ok-bg)"
                                            : status.configured
                                              ? "var(--warn-bg)"
                                              : "var(--bg-muted)"
                                    }
                                    color={
                                        status.connected
                                            ? "var(--ok-fg)"
                                            : status.configured
                                              ? "var(--warn-fg)"
                                              : "var(--text-muted)"
                                    }
                                />
                            </>
                        )}
                    </div>

                    <button
                        type="button"
                        onClick={() => void handleConnect()}
                        disabled={
                            connecting || status?.source_type === "wasm-demo"
                        }
                        style={primaryButtonStyle(
                            connecting || status?.source_type === "wasm-demo",
                        )}
                    >
                        {connecting
                            ? "Connecting…"
                            : status?.connected
                              ? "Reconnect & Refresh Root"
                              : "Connect & Inspect Root"}
                    </button>
                </div>

                {status && (
                    <dl
                        style={{
                            display: "grid",
                            gridTemplateColumns: "max-content 1fr",
                            gap: "8px 24px",
                            margin: 0,
                            fontSize: "14px",
                        }}
                    >
                        <dt style={{ color: "var(--text-muted)" }}>Target</dt>
                        <dd
                            style={{
                                margin: 0,
                                fontFamily:
                                    "ui-monospace, SFMono-Regular, Menlo, monospace",
                                overflowWrap: "anywhere",
                            }}
                        >
                            {status.target || "—"}
                        </dd>

                        {status.source_type === "smb" && (
                            <>
                                <dt style={{ color: "var(--text-muted)" }}>Account</dt>
                                <dd style={{ margin: 0 }}>
                                    {status.username ?? "Anonymous"} (
                                    {status.credentials_configured
                                        ? "credentials configured"
                                        : "no credentials"}
                                    )
                                </dd>
                            </>
                        )}

                        <dt style={{ color: "var(--text-muted)" }}>Status</dt>
                        <dd style={{ margin: 0 }}>
                            {status.message}
                            {status.latency_ms !== null
                                ? ` (${status.latency_ms} ms)`
                                : ""}
                        </dd>

                        {status.checked_at && (
                            <>
                                <dt style={{ color: "var(--text-muted)" }}>
                                    Last checked
                                </dt>
                                <dd style={{ margin: 0 }}>
                                    {status.checked_at}
                                </dd>
                            </>
                        )}
                    </dl>
                )}

                {status &&
                    !status.configured &&
                    status.source_type !== "wasm-demo" && (
                        <div
                            style={{
                                marginTop: "20px",
                                padding: "16px",
                                borderRadius: "8px",
                                background: "var(--bg-subtle)",
                                border: "1px solid #e8eaed",
                                fontSize: "13px",
                                color: "var(--text-secondary)",
                            }}
                        >
                            <strong>
                                How to configure a source via environment
                                variables (.env or Docker):
                            </strong>
                            <pre
                                style={{
                                    margin: "10px 0 0",
                                    padding: "12px",
                                    borderRadius: "6px",
                                    background: "var(--bg-surface)",
                                    border: "1px solid var(--border)",
                                    overflowX: "auto",
                                    fontSize: "12px",
                                }}
                            >
{`# Option 1: Mounted filesystem / NAS mount (recommended for scanning)
BILDER_SOURCE_TYPE=filesystem
BILDER_SOURCE_NAME=NAS Photo Archive
BILDER_SOURCE_PATH=/mnt/nas/photo

# Option 2: Direct read-only SMB connection (e.g., DiskStation)
BILDER_SOURCE_TYPE=smb
BILDER_SOURCE_NAME=DiskStation Photo Archive
BILDER_SMB_HOST=192.168.1.10
BILDER_SMB_SHARE=photo
BILDER_SMB_USERNAME=bilder_ro
BILDER_SMB_PASSWORD=change-me`}
                            </pre>
                        </div>
                    )}
            </section>

            {/* Active / recent Scan Job banner */}
            {scanJob && scanJob.status !== "idle" && (
                <section
                    style={{
                        padding: "16px 20px",
                        borderRadius: "10px",
                        marginBottom: "20px",
                        border:
                            scanJob.status === "completed"
                                ? "1px solid #a8dab5"
                                : scanJob.status === "failed"
                                  ? "1px solid #f28b82"
                                  : "1px solid #aecbfa",
                        background:
                            scanJob.status === "completed"
                                ? "var(--ok-bg)"
                                : scanJob.status === "failed"
                                  ? "var(--err-bg)"
                                  : "#e8f0fe",
                        color: "var(--text-primary)",
                        fontSize: "14px",
                    }}
                >
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: "12px",
                            flexWrap: "wrap",
                        }}
                    >
                        <div style={{ flex: "1 1 320px", minWidth: 0 }}>
                            <strong>
                                {scanJob.status === "running"
                                    ? scanJob.phase === "finalizing"
                                        ? `Finalizing catalogue (${scanJob.rel_path || "Root"})…`
                                        : scanJob.phase === "discovering"
                                          ? `Discovering files in ${scanJob.rel_path || "Root"}…`
                                          : `Scanning ${scanJob.rel_path || "Root"}…`
                                    : scanJob.status === "completed"
                                      ? `Scan completed (Session #${scanJob.scan_session_id ?? "?"})`
                                      : scanJob.status === "cancelled"
                                        ? "Scan cancelled (existing files kept intact)"
                                        : "Scan failed"}
                            </strong>
                            <div
                                style={{
                                    marginTop: "4px",
                                    fontSize: "13px",
                                    color: "var(--text-secondary)",
                                }}
                            >
                                {scanJob.files_processed.toLocaleString()}
                                {scanJob.files_total && scanJob.files_total > 0
                                    ? ` / ${scanJob.files_total.toLocaleString()}`
                                    : ""}{" "}
                                files · {formatBytes(scanJob.bytes_hashed)}
                                {scanJob.status === "running" &&
                                scanJob.items_per_second !== null &&
                                scanJob.items_per_second !== undefined &&
                                scanJob.items_per_second > 0
                                    ? ` · ${scanJob.items_per_second.toFixed(1)} files/s`
                                    : ""}
                                {scanJob.status === "running" &&
                                scanJob.eta_seconds !== null &&
                                scanJob.eta_seconds !== undefined &&
                                scanJob.eta_seconds > 0
                                    ? ` · ETA ${formatDuration(scanJob.eta_seconds)}`
                                    : ""}
                                {scanJob.phase_detail
                                    ? ` · ${scanJob.phase_detail}`
                                    : scanJob.current_file
                                      ? ` · current: ${scanJob.current_file}`
                                      : ""}
                                {scanJob.error ? ` · ${scanJob.error}` : ""}
                            </div>

                            {scanJob.status === "running" &&
                                scanJob.progress_percent !== null &&
                                scanJob.progress_percent !== undefined && (
                                    <div
                                        style={{
                                            marginTop: "8px",
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "10px",
                                        }}
                                    >
                                        <div
                                            role="progressbar"
                                            aria-valuenow={Math.round(
                                                scanJob.progress_percent,
                                            )}
                                            aria-valuemin={0}
                                            aria-valuemax={100}
                                            style={{
                                                flex: 1,
                                                height: "8px",
                                                borderRadius: "999px",
                                                background: "#cbd5e1",
                                                overflow: "hidden",
                                            }}
                                        >
                                            <div
                                                style={{
                                                    width: `${Math.min(100, Math.max(0, scanJob.progress_percent))}%`,
                                                    height: "100%",
                                                    background:
                                                        scanJob.phase ===
                                                        "finalizing"
                                                            ? "#0f766e"
                                                            : "#2563eb",
                                                    borderRadius: "999px",
                                                    transition:
                                                        "width 250ms ease",
                                                }}
                                            />
                                        </div>
                                        <span
                                            style={{
                                                fontSize: "12px",
                                                fontWeight: 700,
                                                color: "var(--link)",
                                                fontFamily:
                                                    "ui-monospace, SFMono-Regular, Menlo, monospace",
                                                minWidth: "46px",
                                                textAlign: "right",
                                            }}
                                        >
                                            {scanJob.progress_percent.toFixed(1)}
                                            %
                                        </span>
                                    </div>
                                )}
                        </div>

                        <div style={{ display: "flex", gap: "8px" }}>
                            {isScanRunning && (
                                <button
                                    type="button"
                                    onClick={() => void handleCancelScan()}
                                    style={secondaryButtonStyle(false)}
                                >
                                    Cancel Scan
                                </button>
                            )}
                            {scanJob.status === "completed" && onNavigate && (
                                <>
                                    <button
                                        type="button"
                                        onClick={() => onNavigate("overview")}
                                        style={secondaryButtonStyle(false)}
                                    >
                                        View Overview
                                    </button>
                                    <button
                                        type="button"
                                        onClick={() => onNavigate("scans")}
                                        style={secondaryButtonStyle(false)}
                                    >
                                        View Scans
                                    </button>
                                </>
                            )}
                        </div>
                    </div>
                </section>
            )}

            {/* Active Estimate progress banner */}
            {estimateJob &&
                (estimateJob.status === "running" ||
                    estimateJob.status === "failed" ||
                    estimateJob.status === "cancelled") && (
                    <section
                        style={{
                            padding: "14px 20px",
                            borderRadius: "10px",
                            marginBottom: "20px",
                            border:
                                estimateJob.status === "failed"
                                    ? "1px solid var(--err-border)"
                                    : "1px solid var(--border)",
                            background:
                                estimateJob.status === "failed"
                                    ? "var(--err-bg)"
                                    : "var(--bg-surface)",
                            fontSize: "14px",
                        }}
                    >
                        <div
                            style={{
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                gap: "12px",
                                flexWrap: "wrap",
                            }}
                        >
                            <div>
                                <strong>
                                    {estimateJob.status === "running"
                                        ? "Estimating folders & sizes (metadata-only, no hashing)…"
                                        : estimateJob.status === "cancelled"
                                          ? "Folder estimate cancelled"
                                          : "Folder estimate failed"}
                                </strong>
                                <div
                                    style={{
                                        marginTop: "4px",
                                        fontSize: "13px",
                                        color: "var(--text-muted)",
                                    }}
                                >
                                    {estimateJob.folders_visited.toLocaleString()}{" "}
                                    folders ·{" "}
                                    {estimateJob.files_counted.toLocaleString()}{" "}
                                    files ·{" "}
                                    {formatBytes(estimateJob.total_bytes)}
                                    {estimateJob.current_folder
                                        ? ` · inspecting: ${estimateJob.current_folder}`
                                        : ""}
                                    {estimateJob.error
                                        ? ` · ${estimateJob.error}`
                                        : ""}
                                </div>
                            </div>

                            {isEstimateRunning && (
                                <button
                                    type="button"
                                    onClick={() => void handleCancelEstimate()}
                                    style={secondaryButtonStyle(false)}
                                >
                                    Cancel Estimate
                                </button>
                            )}
                        </div>
                    </section>
                )}

            {error && (
                <div
                    style={{
                        padding: "14px 16px",
                        borderRadius: "8px",
                        background: "var(--err-bg)",
                        color: "var(--err-fg)",
                        marginBottom: "20px",
                        fontSize: "14px",
                    }}
                >
                    <strong>Error:</strong> {error}
                </div>
            )}

            {/* Folder structure explorer */}
            {listing && (
                <section
                    style={{
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border)",
                        borderRadius: "10px",
                        padding: "24px",
                    }}
                >
                    {/* Breadcrumbs + Actions toolbar */}
                    <div
                        style={{
                            display: "flex",
                            flexWrap: "wrap",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: "12px",
                            marginBottom: "16px",
                        }}
                    >
                        <div
                            style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "6px",
                                flexWrap: "wrap",
                                fontSize: "14px",
                            }}
                        >
                            <button
                                type="button"
                                onClick={() => void loadLayer("", includeHidden)}
                                style={breadcrumbButtonStyle(
                                    currentPath === "",
                                )}
                            >
                                Root
                            </button>
                            {breadcrumbs.map((segment, index) => {
                                const pathUpTo = breadcrumbs
                                    .slice(0, index + 1)
                                    .join("/");
                                const isCurrent =
                                    index === breadcrumbs.length - 1;
                                return (
                                    <span
                                        key={pathUpTo}
                                        style={{
                                            display: "inline-flex",
                                            alignItems: "center",
                                            gap: "6px",
                                        }}
                                    >
                                        <span style={{ color: "#80868b" }}>
                                            /
                                        </span>
                                        <button
                                            type="button"
                                            onClick={() =>
                                                void loadLayer(
                                                    pathUpTo,
                                                    includeHidden,
                                                )
                                            }
                                            style={breadcrumbButtonStyle(
                                                isCurrent,
                                            )}
                                        >
                                            {segment}
                                        </button>
                                    </span>
                                );
                            })}
                        </div>

                        <div
                            style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "10px",
                                flexWrap: "wrap",
                            }}
                        >
                            <button
                                type="button"
                                onClick={() =>
                                    void handleStartEstimate(currentPath)
                                }
                                disabled={isEstimateRunning}
                                style={secondaryButtonStyle(isEstimateRunning)}
                            >
                                {isEstimateRunning
                                    ? "Estimating…"
                                    : currentPath === ""
                                      ? "Estimate Scan Time for All Folders"
                                      : "Estimate Scan Time"}
                            </button>

                            <button
                                type="button"
                                onClick={() =>
                                    void handleStartScan(currentPath)
                                }
                                disabled={
                                    !canScanFromUi ||
                                    isScanRunning ||
                                    rootScanBlocked
                                }
                                title={
                                    !canScanFromUi
                                        ? "Mount as filesystem source to scan from UI"
                                        : rootScanBlocked
                                          ? 'Run "Estimate Scan Time for All Folders" first before scanning the entire root'
                                          : "Run read-only SHA-256 scan into SQLite"
                                }
                                style={secondaryButtonStyle(
                                    !canScanFromUi ||
                                        isScanRunning ||
                                        rootScanBlocked,
                                )}
                            >
                                {isScanRunning
                                    ? "Scan Running…"
                                    : currentPath === ""
                                      ? isCurrentFolderScanned
                                          ? "Rescan Entire Root"
                                          : "Scan Entire Root"
                                      : `${isCurrentFolderScanned ? "Rescan" : "Scan"} "${breadcrumbs[breadcrumbs.length - 1]}"`}
                            </button>
                        </div>
                    </div>

                    {/* Completed Estimate summary bar */}
                    {matchingEstimate && (
                        <div
                            style={{
                                display: "grid",
                                gridTemplateColumns:
                                    "repeat(auto-fit, minmax(150px, 1fr))",
                                gap: "12px",
                                padding: "14px 16px",
                                borderRadius: "8px",
                                background: "var(--bg-subtle)",
                                border: "1px solid #e8eaed",
                                marginBottom: "16px",
                                fontSize: "13px",
                            }}
                        >
                            <div>
                                <div style={{ color: "var(--text-muted)" }}>
                                    Total folders
                                </div>
                                <strong style={{ fontSize: "18px" }}>
                                    {matchingEstimate.total_folders.toLocaleString()}
                                </strong>
                            </div>
                            <div>
                                <div style={{ color: "var(--text-muted)" }}>
                                    Total files
                                </div>
                                <strong style={{ fontSize: "18px" }}>
                                    {matchingEstimate.total_files.toLocaleString()}
                                </strong>
                            </div>
                            <div>
                                <div style={{ color: "var(--text-muted)" }}>
                                    Total size
                                </div>
                                <strong style={{ fontSize: "18px" }}>
                                    {formatBytes(matchingEstimate.total_bytes)}
                                </strong>
                            </div>
                            <div>
                                <div style={{ color: "var(--text-muted)" }}>
                                    Est. full scan (@{" "}
                                    {matchingEstimate.assumed_mb_per_sec} MB/s)
                                </div>
                                <strong style={{ fontSize: "18px" }}>
                                    {formatDuration(
                                        matchingEstimate.estimated_hash_seconds,
                                    )}
                                </strong>
                            </div>
                            <div>
                                <div style={{ color: "var(--text-muted)" }}>
                                    Estimate took
                                </div>
                                <strong style={{ fontSize: "18px" }}>
                                    {(matchingEstimate.duration_ms / 1000).toFixed(
                                        1,
                                    )}
                                    s
                                </strong>
                            </div>
                        </div>
                    )}

                    {/* Sub-toolbar: counts + hidden toggle */}
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: "12px",
                            flexWrap: "wrap",
                            fontSize: "13px",
                            color: "var(--text-muted)",
                            marginBottom: "16px",
                        }}
                    >
                        <div>
                            {loadingFolders
                                ? "Loading folder layer…"
                                : `${listing.folder_count} folder${listing.folder_count === 1 ? "" : "s"} · ${listing.file_count} immediate file${listing.file_count === 1 ? "" : "s"} at this layer`}
                        </div>

                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "8px",
                                cursor: "pointer",
                            }}
                        >
                            <input
                                type="checkbox"
                                checked={includeHidden}
                                onChange={(event) => {
                                    const next = event.target.checked;
                                    setIncludeHidden(next);
                                    void loadLayer(currentPath, next);
                                }}
                            />
                            Show hidden/system entries ({listing.hidden_count})
                        </label>
                    </div>

                    {listing.folders.length === 0 ? (
                        <div
                            style={{
                                padding: "24px",
                                borderRadius: "8px",
                                background: "var(--bg-subtle)",
                                color: "var(--text-muted)",
                                textAlign: "center",
                                fontSize: "14px",
                            }}
                        >
                            No subfolders found at this layer.
                        </div>
                    ) : (
                        <div
                            style={{
                                display: "grid",
                                gridTemplateColumns:
                                    "repeat(auto-fill, minmax(235px, 1fr))",
                                gap: "12px",
                            }}
                        >
                            {listing.folders.map((folder) => {
                                const isSelected =
                                    selectedFolder?.rel_path ===
                                    folder.rel_path;
                                const est = estimateByRelPath.get(
                                    folder.rel_path,
                                );
                                const scanned = folder.last_scan ?? null;
                                return (
                                    <div
                                        key={folder.rel_path}
                                        onClick={() =>
                                            setSelectedFolder(folder)
                                        }
                                        onDoubleClick={() =>
                                            void loadLayer(
                                                folder.rel_path,
                                                includeHidden,
                                            )
                                        }
                                        style={{
                                            border: isSelected
                                                ? "1px solid var(--accent)"
                                                : scanned
                                                  ? "1px solid var(--ok-border)"
                                                  : "1px solid var(--border)",
                                            background: isSelected
                                                ? "var(--accent-soft)"
                                                : scanned
                                                  ? "var(--ok-bg)"
                                                  : "var(--bg-surface)",
                                            borderRadius: "8px",
                                            padding: "14px",
                                            cursor: "pointer",
                                            display: "flex",
                                            flexDirection: "column",
                                            justifyContent: "space-between",
                                            gap: "10px",
                                        }}
                                    >
                                        <div>
                                            <div
                                                style={{
                                                    display: "flex",
                                                    justifyContent:
                                                        "space-between",
                                                    alignItems: "flex-start",
                                                    gap: "8px",
                                                }}
                                            >
                                                <div
                                                    style={{
                                                        fontWeight: 600,
                                                        fontSize: "14px",
                                                        wordBreak: "break-word",
                                                    }}
                                                >
                                                    📁 {folder.name}
                                                </div>
                                                {scanned && (
                                                    <Badge
                                                        label="✓ SCANNED"
                                                        background="var(--ok-bg)"
                                                        color="var(--ok-fg)"
                                                    />
                                                )}
                                            </div>
                                            {scanned && (
                                                <div
                                                    style={{
                                                        marginTop: "5px",
                                                        fontSize: "12px",
                                                        color: "var(--ok-fg)",
                                                    }}
                                                >
                                                    {scanned.present_files.toLocaleString()}{" "}
                                                    files cataloged
                                                    {scanned.completed_at
                                                        ? ` · ${scanned.completed_at.slice(0, 10)}`
                                                        : ""}
                                                </div>
                                            )}
                                            {est ? (
                                                <div
                                                    style={{
                                                        marginTop: "6px",
                                                        fontSize: "12px",
                                                        color: "var(--text-secondary)",
                                                        lineHeight: 1.5,
                                                    }}
                                                >
                                                    <div>
                                                        <strong>
                                                            {formatBytes(
                                                                est.total_bytes,
                                                            )}
                                                        </strong>{" "}
                                                        ·{" "}
                                                        {est.file_count.toLocaleString()}{" "}
                                                        files
                                                    </div>
                                                    <div
                                                        style={{
                                                            color: "var(--text-muted)",
                                                        }}
                                                    >
                                                        {est.folder_count.toLocaleString()}{" "}
                                                        subfolders · est.{" "}
                                                        {formatDuration(
                                                            est.estimated_hash_seconds,
                                                        )}
                                                    </div>
                                                </div>
                                            ) : (
                                                !scanned &&
                                                folder.modified_at && (
                                                    <div
                                                        style={{
                                                            marginTop: "4px",
                                                            fontSize: "12px",
                                                            color: "var(--text-muted)",
                                                        }}
                                                    >
                                                        Updated{" "}
                                                        {folder.modified_at.slice(
                                                            0,
                                                            10,
                                                        )}
                                                    </div>
                                                )
                                            )}
                                        </div>

                                        <div
                                            style={{
                                                display: "flex",
                                                justifyContent: "flex-end",
                                                gap: "6px",
                                            }}
                                        >
                                            {canScanFromUi && (
                                                <button
                                                    type="button"
                                                    disabled={isScanRunning}
                                                    onClick={(event) => {
                                                        event.stopPropagation();
                                                        void handleStartScan(
                                                            folder.rel_path,
                                                        );
                                                    }}
                                                    style={{
                                                        padding: "5px 10px",
                                                        borderRadius: "6px",
                                                        border: scanned
                                                            ? "1px solid var(--ok-border)"
                                                            : "1px solid var(--accent-border)",
                                                        background:
                                                            isScanRunning
                                                                ? "var(--bg-muted)"
                                                                : "var(--bg-surface)",
                                                        color: isScanRunning
                                                            ? "var(--text-faint)"
                                                            : scanned
                                                              ? "var(--ok-fg)"
                                                              : "var(--link)",
                                                        fontSize: "12px",
                                                        fontWeight: 600,
                                                        cursor: isScanRunning
                                                            ? "not-allowed"
                                                            : "pointer",
                                                    }}
                                                >
                                                    {scanned ? "Rescan" : "Scan"}
                                                </button>
                                            )}
                                            <button
                                                type="button"
                                                onClick={(event) => {
                                                    event.stopPropagation();
                                                    void loadLayer(
                                                        folder.rel_path,
                                                        includeHidden,
                                                    );
                                                }}
                                                style={{
                                                    padding: "5px 10px",
                                                    borderRadius: "6px",
                                                    border: "1px solid var(--border-strong)",
                                                    background: "var(--bg-surface)",
                                                    color: "var(--text-secondary)",
                                                    fontSize: "12px",
                                                    cursor: "pointer",
                                                }}
                                            >
                                                Open →
                                            </button>
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                    )}

                    {selectedFolder && selectedTargetHint && (
                        <div
                            style={{
                                marginTop: "20px",
                                padding: "16px",
                                borderRadius: "8px",
                                background: "var(--bg-subtle)",
                                border: "1px solid var(--border)",
                                fontSize: "13px",
                            }}
                        >
                            <div
                                style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "center",
                                    gap: "12px",
                                    flexWrap: "wrap",
                                    marginBottom: "8px",
                                }}
                            >
                                <div style={{ fontWeight: 600 }}>
                                    Selected folder:{" "}
                                    <code>{selectedFolder.rel_path}</code>
                                </div>
                                {canScanFromUi && (
                                    <button
                                        type="button"
                                        disabled={isScanRunning}
                                        onClick={() =>
                                            void handleStartScan(
                                                selectedFolder.rel_path,
                                            )
                                        }
                                        style={primaryButtonStyle(
                                            isScanRunning,
                                        )}
                                    >
                                        {isScanRunning
                                            ? "Scan Running…"
                                            : `${selectedFolder.last_scan ? "Rescan" : "Scan"} "${selectedFolder.name}" into DB`}
                                    </button>
                                )}
                            </div>
                            <div
                                style={{
                                    color: "var(--text-muted)",
                                    marginBottom: "8px",
                                }}
                            >
                                {canScanFromUi
                                    ? "Or run the equivalent CLI command:"
                                    : "Target path inside SMB share (mount read-only as filesystem source to scan):"}
                            </div>
                            <pre
                                style={{
                                    margin: 0,
                                    padding: "10px 12px",
                                    borderRadius: "6px",
                                    background: "var(--bg-surface)",
                                    border: "1px solid var(--border)",
                                    overflowX: "auto",
                                    fontSize: "12px",
                                }}
                            >
                                {canScanFromUi
                                    ? `bilder scan "${selectedTargetHint}" --database bilder.db --source-name "${status?.name ?? "Archive"} (${selectedFolder.rel_path})"`
                                    : selectedTargetHint}
                            </pre>
                        </div>
                    )}
                </section>
            )}
        </section>
    );
}

function primaryButtonStyle(disabled: boolean) {
    return {
        padding: "8px 14px",
        borderRadius: "7px",
        border: disabled ? "1px solid var(--border-strong)" : "1px solid #1a73e8",
        background: disabled ? "#e8eaed" : "#1a73e8",
        color: disabled ? "#5f6368" : "#ffffff",
        fontWeight: 600,
        fontSize: "13px",
        cursor: disabled ? "not-allowed" : "pointer",
    } as const;
}

function secondaryButtonStyle(disabled: boolean) {
    return {
        padding: "8px 14px",
        borderRadius: "7px",
        border: "1px solid var(--border-strong)",
        background: disabled ? "var(--bg-muted)" : "var(--bg-surface)",
        color: disabled ? "#80868b" : "#202124",
        fontWeight: 500,
        fontSize: "13px",
        cursor: disabled ? "not-allowed" : "pointer",
    } as const;
}

function breadcrumbButtonStyle(active: boolean) {
    return {
        padding: "4px 8px",
        borderRadius: "6px",
        border: "1px solid transparent",
        background: active ? "#e8eaed" : "transparent",
        color: active ? "#202124" : "#1a73e8",
        fontWeight: active ? 600 : 500,
        fontSize: "14px",
        cursor: "pointer",
    } as const;
}

function Badge({
    label,
    background,
    color,
}: {
    label: string;
    background: string;
    color: string;
}) {
    return (
        <span
            style={{
                display: "inline-block",
                padding: "3px 8px",
                borderRadius: "999px",
                fontSize: "11px",
                fontWeight: 700,
                letterSpacing: "0.04em",
                background,
                color,
            }}
        >
            {label}
        </span>
    );
}

export default Browse;
