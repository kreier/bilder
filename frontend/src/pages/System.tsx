import { useCallback, useEffect, useState } from "react";

import {
    checkForUpdates,
    clearThumbnailCache,
    FORCE_WASM,
    getCurationExportUrl,
    getDatabaseBackupUrl,
    getSystemInfo,
    getUpdateStatus,
    requestContainerUpdate,
    type SystemInfo,
    type UpdateStatus,
} from "../api/client";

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

    useEffect(() => {
        let active = true;
        Promise.all([getSystemInfo(), getUpdateStatus(false)])
            .then(([sysInfo, updStatus]) => {
                if (!active) {
                    return;
                }
                setInfo(sysInfo);
                setUpdate(updStatus);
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
                <p style={{ marginTop: "8px", color: "#5f6368" }}>
                    Sanitized runtime configuration and release update status
                    (credentials are never exposed).
                </p>
            </div>

            {error && (
                <div
                    style={{
                        padding: "14px 16px",
                        borderRadius: "8px",
                        background: "#fce8e6",
                        color: "#a50e0e",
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
                            background: "#ffffff",
                            border: "1px solid #dfe1e5",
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
                                        border: "1px solid #cbd5e1",
                                        background: "#ffffff",
                                        color: "#0f172a",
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
                                    background: "#fef2f2",
                                    border: "1px solid #fecaca",
                                    color: "#991b1b",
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
                                    <dt style={{ color: "#5f6368" }}>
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

                                    <dt style={{ color: "#5f6368" }}>
                                        Latest Release
                                    </dt>
                                    <dd style={{ margin: 0 }}>
                                        {update.latest_version ? (
                                            <a
                                                href={update.release_url}
                                                target="_blank"
                                                rel="noreferrer"
                                                style={{
                                                    color: "#1d4ed8",
                                                    fontWeight: 600,
                                                    textDecoration: "none",
                                                }}
                                            >
                                                v{update.latest_version} ↗
                                            </a>
                                        ) : (
                                            <span style={{ color: "#64748b" }}>
                                                {update.error ?? "Not checked"}
                                            </span>
                                        )}
                                    </dd>

                                    <dt style={{ color: "#5f6368" }}>
                                        Runtime Mode
                                    </dt>
                                    <dd style={{ margin: 0 }}>
                                        {update.running_in_docker
                                            ? "Docker container"
                                            : "Local host process"}
                                    </dd>

                                    <dt style={{ color: "#5f6368" }}>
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
                                            <span style={{ color: "#64748b" }}>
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
                                        background: "#f8fafc",
                                        border: "1px solid #e2e8f0",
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
                                            color: "#0f172a",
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
                                            border: "1px solid #cbd5e1",
                                            background: "#ffffff",
                                            color: "#334155",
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
                            background: "#ffffff",
                            border: "1px solid #dfe1e5",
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
                            <dt style={{ color: "#5f6368" }}>Application</dt>
                            <dd style={{ margin: 0 }}>{info.application}</dd>

                            <dt style={{ color: "#5f6368" }}>Version</dt>
                            <dd style={{ margin: 0 }}>{info.version}</dd>

                            <dt style={{ color: "#5f6368" }}>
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
                                                color: "#475569",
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

                            <dt style={{ color: "#5f6368" }}>Base Path</dt>
                            <dd
                                style={{
                                    margin: 0,
                                    fontFamily:
                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                }}
                            >
                                {info.base_path}
                            </dd>

                            <dt style={{ color: "#5f6368" }}>Source Type</dt>
                            <dd style={{ margin: 0 }}>
                                {info.source.source_type}
                            </dd>

                            <dt style={{ color: "#5f6368" }}>Source Target</dt>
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

                            <dt style={{ color: "#5f6368" }}>
                                Source Access Mode
                            </dt>
                            <dd style={{ margin: 0 }}>
                                {info.source.read_only_mode
                                    ? "Read-only"
                                    : "Read/Write"}
                            </dd>

                            {info.thumbnail_cache && (
                                <>
                                    <dt style={{ color: "#5f6368" }}>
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
                                                        border: "1px solid #cbd5e1",
                                                        background: "#ffffff",
                                                        color: "#334155",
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
                                                    color: "#047857",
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
                                background: "#ffffff",
                                border: "1px solid #dfe1e5",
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
                                    color: "#475569",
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
                                        border: "1px solid #cbd5e1",
                                        background: "#ffffff",
                                        color: "#0f172a",
                                        textDecoration: "none",
                                        fontWeight: 600,
                                        fontSize: "13.5px",
                                    }}
                                >
                                    Export Curated Data (.json)
                                </a>
                            </div>
                        </section>
                    )}
                </div>
            )}
        </section>
    );
}

export default System;
