import { useCallback, useEffect, useRef, useState } from "react";

import {
    cancelMetadataBackfill,
    checkForUpdates,
    clearThumbnailCache,
    compareCatalogBackup,
    FORCE_WASM,
    getCurationExportUrl,
    getDatabaseBackupUrl,
    getDiagnosticsExportJsonUrl,
    getDiagnosticsExportMarkdown,
    getMetadataBackfillStatus,
    getSystemInfo,
    getUpdateStatus,
    importCurationSnapshot,
    optimizeCatalogDatabase,
    requestContainerUpdate,
    startMetadataBackfill,
    type BackupCompareResult,
    type MetadataBackfillStatus,
    type SystemInfo,
    type UpdateStatus,
} from "../api/client";

function formatSize(bytes: number): string {
    const sign = bytes < 0 ? "-" : "";
    const abs = Math.abs(bytes);
    if (abs >= 1024 * 1024 * 1024) {
        return `${sign}${(abs / (1024 * 1024 * 1024)).toFixed(2)} GB`;
    }
    if (abs >= 1024 * 1024) {
        return `${sign}${(abs / (1024 * 1024)).toFixed(2)} MB`;
    }
    if (abs >= 1024) {
        return `${sign}${(abs / 1024).toFixed(1)} KB`;
    }
    return `${sign}${abs} B`;
}

function formatSignedDelta(value: number): string {
    if (value > 0) return `+${value.toLocaleString()}`;
    if (value < 0) return value.toLocaleString();
    return "0";
}

function System() {
    const [info, setInfo] = useState<SystemInfo | null>(null);
    const [update, setUpdate] = useState<UpdateStatus | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [checking, setChecking] = useState(false);
    const [requesting, setRequesting] = useState(false);
    const [triggerError, setTriggerError] = useState<string | null>(null);
    const [copied, setCopied] = useState(false);
    const [clearingThumbs, setClearingThumbs] = useState(false);
    const [thumbMessage, setThumbMessage] = useState<string | null>(null);
    const [importingCuration, setImportingCuration] = useState(false);
    const [importNotice, setImportNotice] = useState<string | null>(null);
    const [importError, setImportError] = useState<string | null>(null);
    const importFileRef = useRef<HTMLInputElement | null>(null);

    const [comparingBackup, setComparingBackup] = useState(false);
    const [compareError, setCompareError] = useState<string | null>(null);
    const [compareReport, setCompareReport] =
        useState<BackupCompareResult | null>(null);
    const compareFileRef = useRef<HTMLInputElement | null>(null);

    const [backfillJob, setBackfillJob] =
        useState<MetadataBackfillStatus | null>(null);
    const [backfillScope, setBackfillScope] = useState<
        "missing_or_heif" | "heif_only" | "all"
    >("missing_or_heif");
    const [backfillError, setBackfillError] = useState<string | null>(null);

    const [diagMarkdown, setDiagMarkdown] = useState<string | null>(null);
    const [diagBusy, setDiagBusy] = useState(false);
    const [diagCopied, setDiagCopied] = useState(false);
    const [diagError, setDiagError] = useState<string | null>(null);

    const [optimizingDb, setOptimizingDb] = useState(false);
    const [optimizeMsg, setOptimizeMsg] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        Promise.all([
            getSystemInfo(),
            getUpdateStatus(false),
            FORCE_WASM ? Promise.resolve(null) : getMetadataBackfillStatus(),
        ])
            .then(([sysInfo, updStatus, bfStatus]) => {
                if (!active) {
                    return;
                }
                setInfo(sysInfo);
                setUpdate(updStatus);
                if (bfStatus) setBackfillJob(bfStatus);
            })
            .catch((err: unknown) => {
                if (!active) {
                    return;
                }
                setError(
                    err instanceof Error
                        ? err.message
                        : "Could not load system information.",
                );
            });
        return () => {
            active = false;
        };
    }, []);

    useEffect(() => {
        if (backfillJob?.status !== "running") {
            return;
        }
        const timer = window.setInterval(() => {
            getMetadataBackfillStatus()
                .then(setBackfillJob)
                .catch(() => {});
        }, 800);
        return () => window.clearInterval(timer);
    }, [backfillJob?.status]);

    // Poll while a host-triggered container update is in progress
    const triggerState = update?.trigger.state;
    useEffect(() => {
        if (triggerState !== "requested" && triggerState !== "updating") {
            return;
        }
        const timer = window.setInterval(() => {
            getUpdateStatus(false)
                .then((next) => {
                    setUpdate(next);
                    if (
                        info &&
                        next.current_version &&
                        next.current_version !== info.version
                    ) {
                        window.location.reload();
                    }
                })
                .catch(() => {
                    // Expected briefly while Docker restarts the container.
                });
        }, 4000);
        return () => window.clearInterval(timer);
    }, [triggerState, info]);

    const handleCheckUpdates = useCallback(async () => {
        setChecking(true);
        setTriggerError(null);
        try {
            const next = await checkForUpdates();
            setUpdate(next);
        } catch (err: unknown) {
            setTriggerError(
                err instanceof Error
                    ? err.message
                    : "Failed to check for updates.",
            );
        } finally {
            setChecking(false);
        }
    }, []);

    const handleRequestUpdate = useCallback(async () => {
        setRequesting(true);
        setTriggerError(null);
        try {
            const next = await requestContainerUpdate(
                update?.latest_version ?? undefined,
            );
            setUpdate(next);
        } catch (err: unknown) {
            setTriggerError(
                err instanceof Error
                    ? err.message
                    : "Failed to request container update.",
            );
        } finally {
            setRequesting(false);
        }
    }, [update?.latest_version]);

    const handleCopyCommand = useCallback(async (cmd: string) => {
        try {
            await navigator.clipboard.writeText(cmd);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 2000);
        } catch {
            // Clipboard may be unavailable on non-HTTPS LAN origins.
        }
    }, []);

    return (
        <section>
            <div style={{ marginBottom: "28px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    System
                </h1>
                <p style={{ marginTop: "8px", color: "var(--text-muted)" }}>
                    Sanitized runtime configuration and release update status
                    (credentials are never exposed).
                </p>
            </div>

            {error && (
                <div
                    style={{
                        padding: "14px 16px",
                        borderRadius: "8px",
                        background: "var(--err-bg)",
                        color: "var(--err-fg)",
                        marginBottom: "20px",
                    }}
                >
                    {error}
                </div>
            )}

            {!error && !info && <p>Loading system information…</p>}

            {!error && info && (
                <div
                    style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: "20px",
                    }}
                >
                    <section
                        style={{
                            background: "var(--bg-surface)",
                            border: "1px solid var(--border)",
                            borderRadius: "10px",
                            padding: "24px",
                        }}
                    >
                        <div
                            style={{
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                gap: "12px",
                                flexWrap: "wrap",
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
                                    Version &amp; Updates
                                </h2>
                                {update && !update.error && (
                                    <span
                                        style={{
                                            padding: "3px 9px",
                                            borderRadius: "999px",
                                            fontSize: "12px",
                                            fontWeight: 600,
                                            background: update.update_available
                                                ? "#fffbeb"
                                                : "#ecfdf5",
                                            color: update.update_available
                                                ? "#b45309"
                                                : "#047857",
                                            border: `1px solid ${
                                                update.update_available
                                                    ? "#fde68a"
                                                    : "#a7f3d0"
                                            }`,
                                        }}
                                    >
                                        {update.update_available
                                            ? `Update available: v${update.latest_version}`
                                            : "Up to date"}
                                    </span>
                                )}
                            </div>

                            <div
                                style={{
                                    display: "flex",
                                    gap: "8px",
                                    flexWrap: "wrap",
                                }}
                            >
                                <button
                                    type="button"
                                    onClick={() => void handleCheckUpdates()}
                                    disabled={checking}
                                    style={{
                                        padding: "8px 14px",
                                        borderRadius: "7px",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-surface)",
                                        color: "var(--text-primary)",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                        cursor: checking ? "wait" : "pointer",
                                    }}
                                >
                                    {checking ? "Checking…" : "Check for Updates"}
                                </button>

                                {update?.trigger_enabled && (
                                    <button
                                        type="button"
                                        onClick={() => void handleRequestUpdate()}
                                        disabled={
                                            requesting ||
                                            update.trigger.state === "requested" ||
                                            update.trigger.state === "updating"
                                        }
                                        style={{
                                            padding: "8px 14px",
                                            borderRadius: "7px",
                                            border: "1px solid #1d4ed8",
                                            background: "#2563eb",
                                            color: "#ffffff",
                                            fontWeight: 600,
                                            fontSize: "13.5px",
                                            cursor:
                                                requesting ||
                                                update.trigger.state ===
                                                    "requested" ||
                                                update.trigger.state ===
                                                    "updating"
                                                    ? "wait"
                                                    : "pointer",
                                        }}
                                    >
                                        {update.trigger.state === "updating"
                                            ? "Updating Container…"
                                            : update.trigger.state === "requested"
                                              ? "Update Requested…"
                                              : requesting
                                                ? "Requesting…"
                                                : "Update Container"}
                                    </button>
                                )}
                            </div>
                        </div>

                        {triggerError && (
                            <div
                                style={{
                                    padding: "10px 12px",
                                    borderRadius: "7px",
                                    background: "var(--err-bg)",
                                    border: "1px solid var(--err-border)",
                                    color: "var(--err-fg)",
                                    fontSize: "13px",
                                    marginBottom: "14px",
                                }}
                            >
                                {triggerError}
                            </div>
                        )}

                        {update && (
                            <>
                                <dl
                                    style={{
                                        display: "grid",
                                        gridTemplateColumns: "max-content 1fr",
                                        gap: "8px 24px",
                                        margin: 0,
                                        fontSize: "14px",
                                    }}
                                >
                                    <dt style={{ color: "var(--text-muted)" }}>
                                        Installed Version
                                    </dt>
                                    <dd
                                        style={{
                                            margin: 0,
                                            fontFamily:
                                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                                        }}
                                    >
                                        v{update.current_version}
                                    </dd>

                                    <dt style={{ color: "var(--text-muted)" }}>
                                        Latest Release
                                    </dt>
                                    <dd style={{ margin: 0 }}>
                                        {update.latest_version ? (
                                            <a
                                                href={update.release_url}
                                                target="_blank"
                                                rel="noreferrer"
                                                style={{
                                                    color: "var(--link)",
                                                    fontWeight: 600,
                                                    textDecoration: "none",
                                                }}
                                            >
                                                v{update.latest_version} ↗
                                            </a>
                                        ) : (
                                            <span style={{ color: "var(--text-muted)" }}>
                                                {update.error ?? "Not checked"}
                                            </span>
                                        )}
                                    </dd>

                                    <dt style={{ color: "var(--text-muted)" }}>
                                        Runtime Mode
                                    </dt>
                                    <dd style={{ margin: 0 }}>
                                        {update.running_in_docker
                                            ? "Docker container"
                                            : "Local host process"}
                                    </dd>

                                    <dt style={{ color: "var(--text-muted)" }}>
                                        Host Update Trigger
                                    </dt>
                                    <dd style={{ margin: 0 }}>
                                        {update.trigger_enabled ? (
                                            <span>
                                                Enabled ({update.trigger.state})
                                                {update.trigger.message
                                                    ? ` — ${update.trigger.message}`
                                                    : ""}
                                            </span>
                                        ) : (
                                            <span style={{ color: "var(--text-muted)" }}>
                                                Manual (run host script via SSH, or
                                                set{" "}
                                                <code>
                                                    BILDER_ENABLE_UPDATE_TRIGGER=true
                                                </code>{" "}
                                                with{" "}
                                                <code>
                                                    scripts/update-docker.sh
                                                    --check-trigger
                                                </code>
                                                )
                                            </span>
                                        )}
                                    </dd>
                                </dl>

                                <div
                                    style={{
                                        marginTop: "16px",
                                        padding: "12px 14px",
                                        borderRadius: "8px",
                                        background: "var(--bg-subtle)",
                                        border: "1px solid var(--border)",
                                        display: "flex",
                                        justifyContent: "space-between",
                                        alignItems: "center",
                                        gap: "12px",
                                        flexWrap: "wrap",
                                    }}
                                >
                                    <code
                                        style={{
                                            fontFamily:
                                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                                            fontSize: "12.5px",
                                            color: "var(--text-primary)",
                                            overflowWrap: "anywhere",
                                        }}
                                    >
                                        {update.update_command}
                                    </code>
                                    <button
                                        type="button"
                                        onClick={() =>
                                            void handleCopyCommand(
                                                update.update_command,
                                            )
                                        }
                                        style={{
                                            padding: "5px 10px",
                                            borderRadius: "6px",
                                            border: "1px solid var(--border-strong)",
                                            background: "var(--bg-surface)",
                                            color: "var(--text-secondary)",
                                            fontSize: "12px",
                                            fontWeight: 600,
                                            cursor: "pointer",
                                        }}
                                    >
                                        {copied ? "Copied" : "Copy"}
                                    </button>
                                </div>
                            </>
                        )}
                    </section>

                    <section
                        style={{
                            background: "var(--bg-surface)",
                            border: "1px solid var(--border)",
                            borderRadius: "10px",
                            padding: "24px",
                        }}
                    >
                        <h2 style={{ marginTop: 0, fontSize: "18px" }}>
                            Runtime Configuration
                        </h2>
                        <dl
                            style={{
                                display: "grid",
                                gridTemplateColumns: "max-content 1fr",
                                gap: "10px 24px",
                                margin: 0,
                                fontSize: "14px",
                            }}
                        >
                            <dt style={{ color: "var(--text-muted)" }}>Application</dt>
                            <dd style={{ margin: 0 }}>{info.application}</dd>

                            <dt style={{ color: "var(--text-muted)" }}>Version</dt>
                            <dd style={{ margin: 0 }}>{info.version}</dd>

                            <dt style={{ color: "var(--text-muted)" }}>
                                Catalogue DB
                            </dt>
                            <dd
                                style={{
                                    margin: 0,
                                    fontFamily:
                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                }}
                            >
                                {info.catalog_database ?? info.database}
                                {info.catalog_database_size_bytes !== null &&
                                    info.catalog_database_size_bytes !==
                                        undefined && (
                                        <span
                                            style={{
                                                marginLeft: "10px",
                                                color: "var(--text-secondary)",
                                                fontSize: "13px",
                                            }}
                                        >
                                            (
                                            {(
                                                info.catalog_database_size_bytes /
                                                1024
                                            ).toLocaleString(undefined, {
                                                maximumFractionDigits: 1,
                                            })}{" "}
                                            KB)
                                        </span>
                                    )}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Base Path</dt>
                            <dd
                                style={{
                                    margin: 0,
                                    fontFamily:
                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                }}
                            >
                                {info.base_path}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Source Type</dt>
                            <dd style={{ margin: 0 }}>
                                {info.source.source_type}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Source Target</dt>
                            <dd
                                style={{
                                    margin: 0,
                                    fontFamily:
                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                    overflowWrap: "anywhere",
                                }}
                            >
                                {info.source.target || "—"}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>
                                Source Access Mode
                            </dt>
                            <dd style={{ margin: 0 }}>
                                {info.source.read_only_mode
                                    ? "Read-only"
                                    : "Read/Write"}
                            </dd>

                            {info.thumbnail_cache && (
                                <>
                                    <dt style={{ color: "var(--text-muted)" }}>
                                        Thumbnail Cache
                                    </dt>
                                    <dd
                                        style={{
                                            margin: 0,
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "10px",
                                            flexWrap: "wrap",
                                        }}
                                    >
                                        <span>
                                            {info.thumbnail_cache.file_count.toLocaleString()}{" "}
                                            cached{" "}
                                            {info.thumbnail_cache.format.toUpperCase()}{" "}
                                            file(s) ·{" "}
                                            {(
                                                info.thumbnail_cache
                                                    .total_bytes / 1024
                                            ).toLocaleString(undefined, {
                                                maximumFractionDigits: 1,
                                            })}{" "}
                                            KB
                                        </span>
                                        {!FORCE_WASM &&
                                            info.thumbnail_cache.file_count >
                                                0 && (
                                                <button
                                                    type="button"
                                                    disabled={clearingThumbs}
                                                    onClick={() => {
                                                        setClearingThumbs(true);
                                                        setThumbMessage(null);
                                                        clearThumbnailCache()
                                                            .then((res) => {
                                                                setInfo(
                                                                    (prev) =>
                                                                        prev
                                                                            ? {
                                                                                  ...prev,
                                                                                  thumbnail_cache:
                                                                                      res.cache,
                                                                              }
                                                                            : prev,
                                                                );
                                                                setThumbMessage(
                                                                    `Cleared ${res.removed_files.toLocaleString()} thumbnail(s) (${Math.round(res.freed_bytes / 1024).toLocaleString()} KB freed).`,
                                                                );
                                                            })
                                                            .finally(() =>
                                                                setClearingThumbs(
                                                                    false,
                                                                ),
                                                            );
                                                    }}
                                                    style={{
                                                        padding: "4px 10px",
                                                        borderRadius: "6px",
                                                        border: "1px solid var(--border-strong)",
                                                        background: "var(--bg-surface)",
                                                        color: "var(--text-secondary)",
                                                        fontSize: "12px",
                                                        fontWeight: 600,
                                                        cursor: "pointer",
                                                    }}
                                                >
                                                    {clearingThumbs
                                                        ? "Clearing…"
                                                        : "Clear Cache"}
                                                </button>
                                            )}
                                        {thumbMessage && (
                                            <span
                                                style={{
                                                    fontSize: "12px",
                                                    color: "var(--ok-fg)",
                                                    fontWeight: 600,
                                                }}
                                            >
                                                {thumbMessage}
                                            </span>
                                        )}
                                    </dd>
                                </>
                            )}
                        </dl>
                    </section>

                    {!FORCE_WASM && (
                        <section
                            style={{
                                background: "var(--bg-surface)",
                                border: "1px solid var(--border)",
                                borderRadius: "10px",
                                padding: "24px",
                            }}
                        >
                            <h2 style={{ marginTop: 0, fontSize: "18px" }}>
                                Catalogue Backup &amp; Curated Data Export
                            </h2>
                            <p
                                style={{
                                    marginTop: 0,
                                    color: "var(--text-secondary)",
                                    fontSize: "13.5px",
                                    lineHeight: 1.5,
                                }}
                            >
                                Download a crash-safe online SQLite snapshot
                                using <code>sqlite3.backup()</code> (safe even
                                while scans are running), or export your curated
                                virtual collections, manual tags, people, and
                                metadata overrides as portable JSON.
                            </p>
                            <div
                                style={{
                                    display: "flex",
                                    gap: "12px",
                                    flexWrap: "wrap",
                                    alignItems: "center",
                                }}
                            >
                                <a
                                    href={getDatabaseBackupUrl()}
                                    download
                                    style={{
                                        display: "inline-block",
                                        padding: "9px 16px",
                                        borderRadius: "8px",
                                        background: "#2563eb",
                                        color: "#ffffff",
                                        textDecoration: "none",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                    }}
                                >
                                    Download Safe SQLite Backup (.db)
                                </a>
                                <a
                                    href={getCurationExportUrl()}
                                    download
                                    style={{
                                        display: "inline-block",
                                        padding: "9px 16px",
                                        borderRadius: "8px",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-surface)",
                                        color: "var(--text-primary)",
                                        textDecoration: "none",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                    }}
                                >
                                    Export Curated Data (.json)
                                </a>
                                <input
                                    ref={importFileRef}
                                    type="file"
                                    accept="application/json,.json"
                                    style={{ display: "none" }}
                                    onChange={(e) => {
                                        const file = e.target.files?.[0];
                                        e.target.value = "";
                                        if (!file) return;
                                        setImportingCuration(true);
                                        setImportNotice(null);
                                        setImportError(null);
                                        file.text()
                                            .then((txt) => JSON.parse(txt))
                                            .then((parsed) =>
                                                importCurationSnapshot(parsed),
                                            )
                                            .then((res) => {
                                                setImportNotice(
                                                    `Imported: ${res.collections_restored} new collection(s), ${res.collection_links_added} collection link(s), ${res.tags_added} tag(s), ${res.people_added} person link(s), ${res.overrides_applied} override(s), ${res.proposals_updated} proposal decision(s)` +
                                                        (res.unmatched_refs > 0
                                                            ? ` (${res.unmatched_refs} photo ref(s) not in this catalogue).`
                                                            : "."),
                                                );
                                            })
                                            .catch((err: unknown) => {
                                                setImportError(
                                                    err instanceof Error
                                                        ? err.message
                                                        : "Could not import curation JSON.",
                                                );
                                            })
                                            .finally(() =>
                                                setImportingCuration(false),
                                            );
                                    }}
                                />
                                <button
                                    type="button"
                                    disabled={importingCuration}
                                    onClick={() =>
                                        importFileRef.current?.click()
                                    }
                                    style={{
                                        padding: "9px 16px",
                                        borderRadius: "8px",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-subtle)",
                                        color: "var(--text-primary)",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                        cursor: importingCuration
                                            ? "not-allowed"
                                            : "pointer",
                                    }}
                                >
                                    {importingCuration
                                        ? "Importing…"
                                        : "Import Curated Data (.json)"}
                                </button>
                                <input
                                    ref={compareFileRef}
                                    type="file"
                                    accept=".db,.sqlite,.sqlite3,application/x-sqlite3,application/octet-stream"
                                    style={{ display: "none" }}
                                    onChange={(e) => {
                                        const file = e.target.files?.[0];
                                        e.target.value = "";
                                        if (!file) return;
                                        setComparingBackup(true);
                                        setCompareError(null);
                                        setCompareReport(null);
                                        compareCatalogBackup(file)
                                            .then((res) => {
                                                setCompareReport(res);
                                            })
                                            .catch((err: unknown) => {
                                                setCompareError(
                                                    err instanceof Error
                                                        ? err.message
                                                        : "Could not compare SQLite backup.",
                                                );
                                            })
                                            .finally(() =>
                                                setComparingBackup(false),
                                            );
                                    }}
                                />
                                <button
                                    type="button"
                                    disabled={comparingBackup}
                                    onClick={() =>
                                        compareFileRef.current?.click()
                                    }
                                    style={{
                                        padding: "9px 16px",
                                        borderRadius: "8px",
                                        border: "1px solid var(--accent-border)",
                                        background: "var(--accent-soft)",
                                        color: "var(--link)",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                        cursor: comparingBackup
                                            ? "wait"
                                            : "pointer",
                                    }}
                                >
                                    {comparingBackup
                                        ? "Comparing Backup…"
                                        : "Compare Against Older Backup (.db)"}
                                </button>
                            </div>
                            {importNotice && (
                                <p
                                    style={{
                                        margin: "12px 0 0",
                                        fontSize: "13px",
                                        color: "var(--ok-fg)",
                                        fontWeight: 600,
                                    }}
                                >
                                    {importNotice}
                                </p>
                            )}
                            {importError && (
                                <p
                                    style={{
                                        margin: "12px 0 0",
                                        fontSize: "13px",
                                        color: "var(--err-fg)",
                                        fontWeight: 600,
                                    }}
                                >
                                    {importError}
                                </p>
                            )}
                            {compareError && (
                                <p
                                    style={{
                                        margin: "12px 0 0",
                                        fontSize: "13px",
                                        color: "var(--err-fg)",
                                        fontWeight: 600,
                                    }}
                                >
                                    {compareError}
                                </p>
                            )}

                            {compareReport && (
                                <BackupCompareReportCard
                                    report={compareReport}
                                    onClose={() => setCompareReport(null)}
                                />
                            )}
                        </section>
                    )}

                    {!FORCE_WASM && (
                        <section
                            style={{
                                background: "var(--bg-surface)",
                                border: "1px solid var(--border)",
                                borderRadius: "10px",
                                padding: "24px",
                            }}
                        >
                            <h2 style={{ margin: "0 0 8px", fontSize: "18px" }}>
                                Metadata Header Backfill (HEIC / HEIF / CR3 / XMP)
                            </h2>
                            <p
                                style={{
                                    margin: "0 0 14px",
                                    color: "var(--text-muted)",
                                    fontSize: "13.5px",
                                    lineHeight: 1.5,
                                }}
                            >
                                Re-extract EXIF, GPS coordinates, camera/lens, and
                                XMP sidecar headers for already-cataloged files{" "}
                                <strong>without re-hashing your photo archive</strong>.
                                Ideal after upgrading to v1.0.0 to pull GPS &amp; EXIF
                                out of iPhone / Galaxy HEIC/HEIF and Canon CR3 files.
                            </p>

                            <div
                                style={{
                                    display: "flex",
                                    gap: "10px",
                                    flexWrap: "wrap",
                                    alignItems: "center",
                                }}
                            >
                                <select
                                    aria-label="Metadata backfill scope"
                                    value={backfillScope}
                                    disabled={backfillJob?.status === "running"}
                                    onChange={(e) =>
                                        setBackfillScope(
                                            e.target.value as
                                                | "missing_or_heif"
                                                | "heif_only"
                                                | "all",
                                        )
                                    }
                                    style={{
                                        padding: "8px 10px",
                                        borderRadius: "8px",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-surface)",
                                        fontSize: "13.5px",
                                    }}
                                >
                                    <option value="missing_or_heif">
                                        HEIC / CR3 &amp; missing EXIF camera/date (Recommended)
                                    </option>
                                    <option value="heif_only">
                                        HEIC / HEIF / CR3 files only
                                    </option>
                                    <option value="all">
                                        All present files (full header pass)
                                    </option>
                                </select>

                                {backfillJob?.status === "running" ? (
                                    <button
                                        type="button"
                                        onClick={() => {
                                            cancelMetadataBackfill()
                                                .then(setBackfillJob)
                                                .catch(() => {});
                                        }}
                                        style={{
                                            padding: "9px 16px",
                                            borderRadius: "8px",
                                            border: "1px solid var(--err-border)",
                                            background: "var(--err-bg)",
                                            color: "var(--err-fg)",
                                            fontWeight: 600,
                                            fontSize: "13.5px",
                                            cursor: "pointer",
                                        }}
                                    >
                                        Cancel Backfill
                                    </button>
                                ) : (
                                    <button
                                        type="button"
                                        onClick={() => {
                                            setBackfillError(null);
                                            startMetadataBackfill(backfillScope)
                                                .then(setBackfillJob)
                                                .catch((err: unknown) =>
                                                    setBackfillError(
                                                        err instanceof Error
                                                            ? err.message
                                                            : "Could not start metadata backfill.",
                                                    ),
                                                );
                                        }}
                                        style={{
                                            padding: "9px 16px",
                                            borderRadius: "8px",
                                            border: "none",
                                            background: "#0f766e",
                                            color: "#ffffff",
                                            fontWeight: 600,
                                            fontSize: "13.5px",
                                            cursor: "pointer",
                                        }}
                                    >
                                        Run Metadata Backfill
                                    </button>
                                )}
                            </div>

                            {backfillError && (
                                <p
                                    style={{
                                        margin: "10px 0 0",
                                        color: "var(--err-fg)",
                                        fontSize: "13px",
                                    }}
                                >
                                    {backfillError}
                                </p>
                            )}

                            {backfillJob && backfillJob.status !== "idle" && (
                                <div
                                    style={{
                                        marginTop: "14px",
                                        padding: "12px 14px",
                                        borderRadius: "8px",
                                        background:
                                            backfillJob.status === "completed"
                                                ? "var(--ok-bg)"
                                                : backfillJob.status === "failed"
                                                  ? "var(--err-bg)"
                                                  : "var(--bg-subtle)",
                                        border:
                                            backfillJob.status === "completed"
                                                ? "1px solid var(--ok-border)"
                                                : backfillJob.status === "failed"
                                                  ? "1px solid var(--err-border)"
                                                  : "1px solid var(--border)",
                                        color:
                                            backfillJob.status === "completed"
                                                ? "var(--ok-fg)"
                                                : backfillJob.status === "failed"
                                                  ? "var(--err-fg)"
                                                  : "var(--text-primary)",
                                        fontSize: "13px",
                                    }}
                                >
                                    <div
                                        style={{
                                            display: "flex",
                                            justifyContent: "space-between",
                                            gap: "10px",
                                            flexWrap: "wrap",
                                        }}
                                    >
                                        <strong>
                                            {backfillJob.status === "running"
                                                ? backfillJob.phase_detail ||
                                                  "Extracting headers…"
                                                : backfillJob.status === "completed"
                                                  ? `Backfill complete: ${backfillJob.files_processed.toLocaleString()} files checked · +${backfillJob.observations_added.toLocaleString()} observations · +${backfillJob.gps_gained.toLocaleString()} newly geotagged photo(s)`
                                                  : `Backfill ${backfillJob.status}${backfillJob.error ? `: ${backfillJob.error}` : ""}`}
                                        </strong>
                                        {backfillJob.status === "running" && (
                                            <span
                                                style={{
                                                    fontFamily:
                                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                                    fontSize: "12px",
                                                    color: "var(--text-secondary)",
                                                }}
                                            >
                                                {backfillJob.progress_percent ?? 0}%
                                                {backfillJob.items_per_second
                                                    ? ` · ${backfillJob.items_per_second} files/s`
                                                    : ""}
                                                {typeof backfillJob.eta_seconds ===
                                                "number"
                                                    ? ` · ETA ${backfillJob.eta_seconds}s`
                                                    : ""}
                                            </span>
                                        )}
                                    </div>
                                    {backfillJob.status === "running" && (
                                        <div
                                            style={{
                                                marginTop: "8px",
                                                height: "6px",
                                                borderRadius: "999px",
                                                background: "var(--bg-muted)",
                                                overflow: "hidden",
                                            }}
                                        >
                                            <div
                                                style={{
                                                    width: `${backfillJob.progress_percent ?? 4}%`,
                                                    height: "100%",
                                                    background: "#14b8a6",
                                                    transition: "width 250ms ease",
                                                }}
                                            />
                                        </div>
                                    )}
                                </div>
                            )}
                        </section>
                    )}

                    {!FORCE_WASM && (
                        <section
                            style={{
                                background: "var(--bg-surface)",
                                border: "1px solid var(--border)",
                                borderRadius: "10px",
                                padding: "24px",
                            }}
                        >
                            <h2 style={{ margin: "0 0 8px", fontSize: "18px" }}>
                                Diagnostic Details Export &amp; SQLite Maintenance
                            </h2>
                            <p
                                style={{
                                    margin: "0 0 14px",
                                    color: "var(--text-muted)",
                                    fontSize: "13.5px",
                                    lineHeight: 1.5,
                                }}
                            >
                                Export a sanitized snapshot of runtime versions,
                                SQLite table/index sizes (<code>dbstat</code>),
                                format breakdown, metadata/GPS coverage, and
                                analysis progress for troubleshooting or release
                                benchmarking.{" "}
                                <strong>
                                    Privacy-safe: contains zero filenames, paths,
                                    GPS coordinates, or personal metadata.
                                </strong>
                            </p>

                            <div
                                style={{
                                    display: "flex",
                                    gap: "10px",
                                    flexWrap: "wrap",
                                    alignItems: "center",
                                }}
                            >
                                <button
                                    type="button"
                                    disabled={diagBusy}
                                    onClick={() => {
                                        setDiagBusy(true);
                                        setDiagError(null);
                                        getDiagnosticsExportMarkdown()
                                            .then(async (res) => {
                                                setDiagMarkdown(res.markdown);
                                                try {
                                                    await navigator.clipboard.writeText(
                                                        res.markdown,
                                                    );
                                                    setDiagCopied(true);
                                                    window.setTimeout(
                                                        () =>
                                                            setDiagCopied(
                                                                false,
                                                            ),
                                                        2500,
                                                    );
                                                } catch {
                                                    // Preview box below still allows manual copy
                                                }
                                            })
                                            .catch((err: unknown) =>
                                                setDiagError(
                                                    err instanceof Error
                                                        ? err.message
                                                        : "Could not build diagnostics export.",
                                                ),
                                            )
                                            .finally(() => setDiagBusy(false));
                                    }}
                                    style={{
                                        padding: "9px 16px",
                                        borderRadius: "8px",
                                        border: "none",
                                        background: "#2563eb",
                                        color: "#ffffff",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                        cursor: diagBusy ? "wait" : "pointer",
                                    }}
                                >
                                    {diagBusy
                                        ? "Generating…"
                                        : diagCopied
                                          ? "✓ Copied Markdown Summary"
                                          : "Copy Diagnostics (Markdown)"}
                                </button>

                                <a
                                    href={getDiagnosticsExportJsonUrl()}
                                    download
                                    style={{
                                        display: "inline-block",
                                        padding: "9px 16px",
                                        borderRadius: "8px",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-surface)",
                                        color: "var(--text-primary)",
                                        textDecoration: "none",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                    }}
                                >
                                    Download Diagnostics (.json)
                                </a>

                                <button
                                    type="button"
                                    disabled={optimizingDb}
                                    onClick={() => {
                                        setOptimizingDb(true);
                                        setOptimizeMsg(null);
                                        optimizeCatalogDatabase()
                                            .then((res) => {
                                                setOptimizeMsg(
                                                    `SQLite optimized (journal: ${res.journal_mode}, size: ${formatSize(res.database_size_bytes)}).`,
                                                );
                                            })
                                            .catch((err: unknown) =>
                                                setOptimizeMsg(
                                                    err instanceof Error
                                                        ? err.message
                                                        : "Optimization failed.",
                                                ),
                                            )
                                            .finally(() =>
                                                setOptimizingDb(false),
                                            );
                                    }}
                                    style={{
                                        padding: "9px 16px",
                                        borderRadius: "8px",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-subtle)",
                                        color: "var(--text-primary)",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                        cursor: optimizingDb
                                            ? "wait"
                                            : "pointer",
                                    }}
                                >
                                    {optimizingDb
                                        ? "Optimizing…"
                                        : "Optimize SQLite & WAL Checkpoint"}
                                </button>
                            </div>

                            {diagError && (
                                <p
                                    style={{
                                        margin: "10px 0 0",
                                        color: "var(--err-fg)",
                                        fontSize: "13px",
                                    }}
                                >
                                    {diagError}
                                </p>
                            )}
                            {optimizeMsg && (
                                <p
                                    style={{
                                        margin: "10px 0 0",
                                        color: "var(--ok-fg)",
                                        fontSize: "13px",
                                        fontWeight: 600,
                                    }}
                                >
                                    {optimizeMsg}
                                </p>
                            )}
                            {diagMarkdown && (
                                <div style={{ marginTop: "14px" }}>
                                    <div
                                        style={{
                                            display: "flex",
                                            justifyContent: "space-between",
                                            alignItems: "center",
                                            marginBottom: "6px",
                                            fontSize: "12px",
                                            color: "var(--text-muted)",
                                        }}
                                    >
                                        <span>
                                            Sanitized Markdown Diagnostics Preview
                                        </span>
                                        <button
                                            type="button"
                                            onClick={() => setDiagMarkdown(null)}
                                            style={{
                                                border: "none",
                                                background: "transparent",
                                                color: "var(--text-secondary)",
                                                cursor: "pointer",
                                                fontSize: "12px",
                                            }}
                                        >
                                            Hide
                                        </button>
                                    </div>
                                    <pre
                                        style={{
                                            margin: 0,
                                            padding: "12px 14px",
                                            borderRadius: "8px",
                                            background: "#0f172a",
                                            color: "#e2e8f0",
                                            fontSize: "12px",
                                            overflowX: "auto",
                                            maxHeight: "320px",
                                            fontFamily:
                                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                                        }}
                                    >
                                        {diagMarkdown}
                                    </pre>
                                </div>
                            )}
                        </section>
                    )}
                </div>
            )}
        </section>
    );
}

export default System;

function BackupCompareReportCard({
    report,
    onClose,
}: {
    report: BackupCompareResult;
    onClose: () => void;
}) {
    const { backup, current, delta, changes } = report;
    const totalMoved = changes.moved_count + changes.retained_elsewhere_count;
    const monoFont = "ui-monospace, SFMono-Regular, Menlo, monospace";

    return (
        <div
            style={{
                marginTop: "20px",
                padding: "18px 20px",
                borderRadius: "10px",
                border: "1px solid var(--border-strong)",
                background: "var(--bg-subtle)",
            }}
        >
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "12px",
                    flexWrap: "wrap",
                    marginBottom: "14px",
                }}
            >
                <div>
                    <h3 style={{ margin: 0, fontSize: "16px", color: "var(--text-primary)" }}>
                        Read-Only Backup Comparison Report
                    </h3>
                    <div
                        style={{
                            marginTop: "4px",
                            fontSize: "12.5px",
                            color: "var(--text-secondary)",
                        }}
                    >
                        Comparing older snapshot{" "}
                        <code style={{ fontFamily: monoFont }}>
                            {backup.label}
                        </code>{" "}
                        (latest scan:{" "}
                        {backup.latest_scan_at?.slice(0, 19).replace("T", " ") ??
                            "none"}
                        ) against live catalogue{" "}
                        <code style={{ fontFamily: monoFont }}>
                            {current.label}
                        </code>
                        {report.root_path_remapped &&
                            " · matched by relative path across different mount root"}
                        .
                    </div>
                </div>
                <button
                    type="button"
                    onClick={onClose}
                    style={{
                        padding: "5px 10px",
                        borderRadius: "6px",
                        border: "1px solid var(--border-strong)",
                        background: "var(--bg-surface)",
                        color: "var(--text-secondary)",
                        fontSize: "12px",
                        fontWeight: 600,
                        cursor: "pointer",
                    }}
                >
                    Dismiss Report
                </button>
            </div>

            {/* 5-bucket file integrity KPI tiles */}
            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
                    gap: "10px",
                    marginBottom: "16px",
                }}
            >
                <CompareTile
                    label="Unchanged (Verified)"
                    value={changes.unchanged_count.toLocaleString()}
                    sub={formatSize(changes.unchanged_bytes)}
                    tone="ok"
                />
                <CompareTile
                    label="Added Files"
                    value={`+${changes.added_count.toLocaleString()}`}
                    sub={formatSize(changes.added_bytes)}
                    tone="info"
                />
                <CompareTile
                    label="Moved / Deduplicated"
                    value={totalMoved.toLocaleString()}
                    sub={
                        changes.retained_elsewhere_count > 0
                            ? `${changes.moved_count} moved · ${changes.retained_elsewhere_count} copy kept`
                            : "same SHA-256 elsewhere"
                    }
                    tone="neutral"
                />
                <CompareTile
                    label="Lost Content"
                    value={changes.lost_count.toLocaleString()}
                    sub={
                        changes.lost_count > 0
                            ? `${formatSize(changes.lost_bytes)} not found`
                            : "no unique files lost"
                    }
                    tone={changes.lost_count > 0 ? "warn" : "ok"}
                />
                <CompareTile
                    label="SHA-256 Changed"
                    value={changes.modified_sha256_count.toLocaleString()}
                    sub={
                        changes.modified_sha256_count > 0
                            ? "potential bit-rot or edit"
                            : "0 byte-level changes"
                    }
                    tone={changes.modified_sha256_count > 0 ? "danger" : "ok"}
                />
            </div>

            {/* Snapshot summary comparison table */}
            <div
                style={{
                    overflowX: "auto",
                    background: "var(--bg-surface)",
                    border: "1px solid var(--border)",
                    borderRadius: "8px",
                    marginBottom: "16px",
                }}
            >
                <table
                    style={{
                        width: "100%",
                        borderCollapse: "collapse",
                        fontSize: "13px",
                    }}
                >
                    <thead>
                        <tr
                            style={{
                                background: "var(--bg-muted)",
                                textAlign: "left",
                                color: "var(--text-secondary)",
                            }}
                        >
                            <th style={{ padding: "8px 12px" }}>Metric</th>
                            <th style={{ padding: "8px 12px", textAlign: "right" }}>
                                Older Backup
                            </th>
                            <th style={{ padding: "8px 12px", textAlign: "right" }}>
                                Current Live
                            </th>
                            <th style={{ padding: "8px 12px", textAlign: "right" }}>
                                Delta
                            </th>
                        </tr>
                    </thead>
                    <tbody>
                        {[
                            {
                                label: "Active Photos",
                                oldVal: backup.photos_active.toLocaleString(),
                                curVal: current.photos_active.toLocaleString(),
                                d: formatSignedDelta(delta.photos_active),
                            },
                            {
                                label: "Present Physical Files",
                                oldVal: backup.files_present.toLocaleString(),
                                curVal: current.files_present.toLocaleString(),
                                d: formatSignedDelta(delta.files_present),
                            },
                            {
                                label: "Total Archive Size",
                                oldVal: formatSize(backup.total_bytes),
                                curVal: formatSize(current.total_bytes),
                                d:
                                    delta.total_bytes > 0
                                        ? `+${formatSize(delta.total_bytes)}`
                                        : formatSize(delta.total_bytes),
                            },
                            {
                                label: "Geotagged Photos",
                                oldVal: backup.photos_with_gps.toLocaleString(),
                                curVal: current.photos_with_gps.toLocaleString(),
                                d: formatSignedDelta(delta.photos_with_gps),
                            },
                            {
                                label: "Collections / Tags / People",
                                oldVal: `${backup.collections} / ${backup.tags} / ${backup.people}`,
                                curVal: `${current.collections} / ${current.tags} / ${current.people}`,
                                d: `${formatSignedDelta(delta.collections)} / ${formatSignedDelta(delta.tags)} / ${formatSignedDelta(delta.people)}`,
                            },
                            {
                                label: "Manual Metadata Overrides",
                                oldVal: backup.manual_overrides.toLocaleString(),
                                curVal: current.manual_overrides.toLocaleString(),
                                d: formatSignedDelta(delta.manual_overrides),
                            },
                            {
                                label: "SQLite Database File",
                                oldVal: formatSize(backup.database_size_bytes),
                                curVal: formatSize(current.database_size_bytes),
                                d:
                                    delta.database_size_bytes > 0
                                        ? `+${formatSize(delta.database_size_bytes)}`
                                        : formatSize(delta.database_size_bytes),
                            },
                        ].map((row) => (
                            <tr
                                key={row.label}
                                style={{ borderTop: "1px solid var(--border)" }}
                            >
                                <td style={{ padding: "7px 12px", fontWeight: 500 }}>
                                    {row.label}
                                </td>
                                <td
                                    style={{
                                        padding: "7px 12px",
                                        textAlign: "right",
                                        fontFamily: monoFont,
                                        color: "var(--text-muted)",
                                    }}
                                >
                                    {row.oldVal}
                                </td>
                                <td
                                    style={{
                                        padding: "7px 12px",
                                        textAlign: "right",
                                        fontFamily: monoFont,
                                        fontWeight: 600,
                                    }}
                                >
                                    {row.curVal}
                                </td>
                                <td
                                    style={{
                                        padding: "7px 12px",
                                        textAlign: "right",
                                        fontFamily: monoFont,
                                        color: row.d.startsWith("+")
                                            ? "#047857"
                                            : row.d.startsWith("-")
                                              ? "#b45309"
                                              : "#64748b",
                                    }}
                                >
                                    {row.d}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>

            {/* Detailed samples for critical / noteworthy changes */}
            {changes.modified_sha256_samples.length > 0 && (
                <div
                    style={{
                        marginBottom: "14px",
                        padding: "12px 14px",
                        borderRadius: "8px",
                        background: "var(--err-bg)",
                        border: "1px solid var(--err-border)",
                    }}
                >
                    <div
                        style={{
                            fontWeight: 700,
                            fontSize: "13px",
                            color: "var(--err-fg)",
                            marginBottom: "6px",
                        }}
                    >
                        SHA-256 Changed at Same Path (Potential Bit-Rot or
                        In-Place Edit) — showing{" "}
                        {changes.modified_sha256_samples.length} of{" "}
                        {changes.modified_sha256_count}
                    </div>
                    <ul
                        style={{
                            margin: 0,
                            paddingLeft: "18px",
                            fontSize: "12px",
                            fontFamily: monoFont,
                            color: "#7f1d1d",
                            maxHeight: "180px",
                            overflowY: "auto",
                        }}
                    >
                        {changes.modified_sha256_samples.map((m) => (
                            <li key={m.rel_path} style={{ marginBottom: "4px" }}>
                                <strong>{m.rel_path}</strong> (
                                {m.old_sha256.slice(0, 10)}… →{" "}
                                {m.new_sha256.slice(0, 10)}…,{" "}
                                {formatSize(m.old_size_bytes)} →{" "}
                                {formatSize(m.new_size_bytes)})
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            {changes.lost_samples.length > 0 && (
                <div
                    style={{
                        marginBottom: "14px",
                        padding: "12px 14px",
                        borderRadius: "8px",
                        background: "var(--warn-bg)",
                        border: "1px solid var(--warn-border)",
                    }}
                >
                    <div
                        style={{
                            fontWeight: 700,
                            fontSize: "13px",
                            color: "var(--warn-fg)",
                            marginBottom: "6px",
                        }}
                    >
                        Lost / Missing Content (no byte-identical copy found in
                        current archive) — showing {changes.lost_samples.length}{" "}
                        of {changes.lost_count}
                    </div>
                    <ul
                        style={{
                            margin: 0,
                            paddingLeft: "18px",
                            fontSize: "12px",
                            fontFamily: monoFont,
                            color: "var(--warn-fg)",
                            maxHeight: "180px",
                            overflowY: "auto",
                        }}
                    >
                        {changes.lost_samples.map((f) => (
                            <li key={f.rel_path} style={{ marginBottom: "3px" }}>
                                {f.rel_path} ({formatSize(f.size_bytes)})
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            {changes.moved_samples.length > 0 && (
                <details style={{ marginBottom: "10px", fontSize: "12.5px" }}>
                    <summary
                        style={{
                            cursor: "pointer",
                            fontWeight: 600,
                            color: "var(--text-secondary)",
                        }}
                    >
                        Moved / Deduplicated Files ({totalMoved.toLocaleString()}
                        , showing {changes.moved_samples.length})
                    </summary>
                    <ul
                        style={{
                            margin: "6px 0 0",
                            paddingLeft: "18px",
                            fontSize: "12px",
                            fontFamily: monoFont,
                            color: "var(--text-secondary)",
                            maxHeight: "160px",
                            overflowY: "auto",
                        }}
                    >
                        {changes.moved_samples.map((m, idx) => (
                            <li key={`${m.old_path}-${idx}`}>
                                {m.old_path} → {m.new_path}{" "}
                                {m.kind === "retained_elsewhere"
                                    ? "(duplicate copy kept)"
                                    : ""}
                            </li>
                        ))}
                    </ul>
                </details>
            )}

            {changes.added_samples.length > 0 && (
                <details style={{ fontSize: "12.5px" }}>
                    <summary
                        style={{
                            cursor: "pointer",
                            fontWeight: 600,
                            color: "var(--ok-fg)",
                        }}
                    >
                        Added Files ({changes.added_count.toLocaleString()},
                        showing {changes.added_samples.length})
                    </summary>
                    <ul
                        style={{
                            margin: "6px 0 0",
                            paddingLeft: "18px",
                            fontSize: "12px",
                            fontFamily: monoFont,
                            color: "var(--text-secondary)",
                            maxHeight: "160px",
                            overflowY: "auto",
                        }}
                    >
                        {changes.added_samples.map((f) => (
                            <li key={f.rel_path}>
                                + {f.rel_path} ({formatSize(f.size_bytes)})
                            </li>
                        ))}
                    </ul>
                </details>
            )}
        </div>
    );
}

function CompareTile({
    label,
    value,
    sub,
    tone,
}: {
    label: string;
    value: string;
    sub: string;
    tone: "ok" | "info" | "neutral" | "warn" | "danger";
}) {
    const palette = {
        ok: { bg: "var(--ok-bg)", border: "var(--ok-border)", text: "var(--ok-fg)" },
        info: { bg: "var(--accent-soft)", border: "var(--accent-border)", text: "var(--link)" },
        neutral: { bg: "var(--bg-surface)", border: "var(--border)", text: "var(--text-primary)" },
        warn: { bg: "var(--warn-bg)", border: "var(--warn-border)", text: "var(--warn-fg)" },
        danger: { bg: "var(--err-bg)", border: "var(--err-border)", text: "var(--err-fg)" },
    }[tone];

    return (
        <div
            style={{
                background: palette.bg,
                border: `1px solid ${palette.border}`,
                borderRadius: "8px",
                padding: "10px 12px",
            }}
        >
            <div
                style={{
                    fontSize: "11px",
                    fontWeight: 700,
                    textTransform: "uppercase",
                    letterSpacing: "0.04em",
                    color: "var(--text-muted)",
                }}
            >
                {label}
            </div>
            <div
                style={{
                    fontSize: "20px",
                    fontWeight: 700,
                    color: palette.text,
                    marginTop: "2px",
                }}
            >
                {value}
            </div>
            <div style={{ fontSize: "11.5px", color: "var(--text-muted)", marginTop: "2px" }}>
                {sub}
            </div>
        </div>
    );
}
