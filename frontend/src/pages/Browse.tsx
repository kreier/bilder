import { useCallback, useEffect, useState } from "react";

import {
    connectSource,
    getSourceFolders,
    getSourceStatus,
    type FolderEntry,
    type FolderListing,
    type SourceStatus,
} from "../api/client";

function Browse() {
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

    useEffect(() => {
        let active = true;
        getSourceStatus()
            .then((initialStatus) => {
                if (!active) {
                    return;
                }
                setStatus(initialStatus);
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

    const breadcrumbs = currentPath ? currentPath.split("/") : [];

    const selectedTargetHint =
        selectedFolder && status
            ? status.source_type === "filesystem"
                ? `${status.target.replace(/\/+$/, "")}/${selectedFolder.rel_path}`
                : `${status.target.replace(/\/+$/, "")}/${selectedFolder.rel_path}`
            : null;

    return (
        <section>
            <div style={{ marginBottom: "28px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    Browse
                </h1>
                <p style={{ marginTop: "8px", color: "#5f6368" }}>
                    Verify connectivity to your configured photo source and
                    inspect folders one layer at a time (read-only, no recursive
                    hashing).
                </p>
            </div>

            {/* Source connection card */}
            <section
                style={{
                    background: "#ffffff",
                    border: "1px solid #dfe1e5",
                    borderRadius: "10px",
                    padding: "24px",
                    marginBottom: "24px",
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
                                    background="#e8f0fe"
                                    color="#1967d2"
                                />
                                <Badge
                                    label="READ-ONLY"
                                    background="#f1f3f4"
                                    color="#3c4043"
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
                                            ? "#e6f4ea"
                                            : status.configured
                                              ? "#fef7e0"
                                              : "#f1f3f4"
                                    }
                                    color={
                                        status.connected
                                            ? "#137333"
                                            : status.configured
                                              ? "#b06000"
                                              : "#5f6368"
                                    }
                                />
                            </>
                        )}
                    </div>

                    <button
                        type="button"
                        onClick={() => void handleConnect()}
                        disabled={connecting || status?.source_type === "wasm-demo"}
                        style={{
                            padding: "9px 16px",
                            borderRadius: "7px",
                            border: "1px solid #1a73e8",
                            background:
                                connecting || status?.source_type === "wasm-demo"
                                    ? "#e8eaed"
                                    : "#1a73e8",
                            color:
                                connecting || status?.source_type === "wasm-demo"
                                    ? "#5f6368"
                                    : "#ffffff",
                            fontWeight: 600,
                            fontSize: "14px",
                            cursor:
                                connecting || status?.source_type === "wasm-demo"
                                    ? "not-allowed"
                                    : "pointer",
                        }}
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
                        <dt style={{ color: "#5f6368" }}>Target</dt>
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
                                <dt style={{ color: "#5f6368" }}>Account</dt>
                                <dd style={{ margin: 0 }}>
                                    {status.username ?? "Anonymous"} (
                                    {status.credentials_configured
                                        ? "credentials configured"
                                        : "no credentials"}
                                    )
                                </dd>
                            </>
                        )}

                        <dt style={{ color: "#5f6368" }}>Status</dt>
                        <dd style={{ margin: 0 }}>
                            {status.message}
                            {status.latency_ms !== null
                                ? ` (${status.latency_ms} ms)`
                                : ""}
                        </dd>

                        {status.checked_at && (
                            <>
                                <dt style={{ color: "#5f6368" }}>
                                    Last checked
                                </dt>
                                <dd style={{ margin: 0 }}>
                                    {status.checked_at}
                                </dd>
                            </>
                        )}
                    </dl>
                )}

                {status && !status.configured && status.source_type !== "wasm-demo" && (
                    <div
                        style={{
                            marginTop: "20px",
                            padding: "16px",
                            borderRadius: "8px",
                            background: "#f8f9fa",
                            border: "1px solid #e8eaed",
                            fontSize: "13px",
                            color: "#3c4043",
                        }}
                    >
                        <strong>How to configure a source via environment variables (.env or Docker):</strong>
                        <pre
                            style={{
                                margin: "10px 0 0",
                                padding: "12px",
                                borderRadius: "6px",
                                background: "#ffffff",
                                border: "1px solid #dfe1e5",
                                overflowX: "auto",
                                fontSize: "12px",
                            }}
                        >
{`# Option 1: Mounted filesystem / NAS mount (recommended on Pi 4)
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

            {error && (
                <div
                    style={{
                        padding: "14px 16px",
                        borderRadius: "8px",
                        background: "#fce8e6",
                        color: "#a50e0e",
                        marginBottom: "24px",
                        fontSize: "14px",
                    }}
                >
                    <strong>Source error:</strong> {error}
                </div>
            )}

            {/* Folder structure explorer */}
            {listing && (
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
                                style={breadcrumbButtonStyle(currentPath === "")}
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

                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "8px",
                                fontSize: "13px",
                                color: "#5f6368",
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

                    <div
                        style={{
                            fontSize: "13px",
                            color: "#5f6368",
                            marginBottom: "16px",
                        }}
                    >
                        {loadingFolders
                            ? "Loading folder layer…"
                            : `${listing.folder_count} folder${listing.folder_count === 1 ? "" : "s"} · ${listing.file_count} immediate file${listing.file_count === 1 ? "" : "s"} at this layer`}
                    </div>

                    {listing.folders.length === 0 ? (
                        <div
                            style={{
                                padding: "24px",
                                borderRadius: "8px",
                                background: "#f8f9fa",
                                color: "#5f6368",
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
                                    "repeat(auto-fill, minmax(220px, 1fr))",
                                gap: "12px",
                            }}
                        >
                            {listing.folders.map((folder) => {
                                const isSelected =
                                    selectedFolder?.rel_path === folder.rel_path;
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
                                                ? "1px solid #1a73e8"
                                                : "1px solid #dfe1e5",
                                            background: isSelected
                                                ? "#f0f6ff"
                                                : "#ffffff",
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
                                                    fontWeight: 600,
                                                    fontSize: "14px",
                                                    wordBreak: "break-word",
                                                }}
                                            >
                                                📁 {folder.name}
                                            </div>
                                            {folder.modified_at && (
                                                <div
                                                    style={{
                                                        marginTop: "4px",
                                                        fontSize: "12px",
                                                        color: "#5f6368",
                                                    }}
                                                >
                                                    Updated{" "}
                                                    {folder.modified_at.slice(
                                                        0,
                                                        10,
                                                    )}
                                                </div>
                                            )}
                                        </div>

                                        <div
                                            style={{
                                                display: "flex",
                                                justifyContent: "flex-end",
                                            }}
                                        >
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
                                                    border: "1px solid #dadce0",
                                                    background: "#ffffff",
                                                    color: "#3c4043",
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
                                background: "#f8f9fa",
                                border: "1px solid #dfe1e5",
                                fontSize: "13px",
                            }}
                        >
                            <div
                                style={{
                                    fontWeight: 600,
                                    marginBottom: "6px",
                                }}
                            >
                                Selected folder: <code>{selectedFolder.rel_path}</code>
                            </div>
                            <div style={{ color: "#5f6368", marginBottom: "8px" }}>
                                {status?.source_type === "filesystem"
                                    ? "Run a targeted read-only scan of this folder via CLI:"
                                    : "Target path inside SMB share (mount read-only to run the filesystem scanner CLI):"}
                            </div>
                            <pre
                                style={{
                                    margin: 0,
                                    padding: "10px 12px",
                                    borderRadius: "6px",
                                    background: "#ffffff",
                                    border: "1px solid #dfe1e5",
                                    overflowX: "auto",
                                    fontSize: "12px",
                                }}
                            >
                                {status?.source_type === "filesystem"
                                    ? `bilder scan "${selectedTargetHint}" --database bilder.db --source-name "${status.name} (${selectedFolder.rel_path})"`
                                    : selectedTargetHint}
                            </pre>
                        </div>
                    )}
                </section>
            )}
        </section>
    );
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
