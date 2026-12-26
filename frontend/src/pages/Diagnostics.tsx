import { useCallback, useEffect, useState } from "react";

import {
    connectSource,
    FORCE_WASM,
    getDiagnosticsExportJsonUrl,
    getDiagnosticsExportMarkdown,
    getHealth,
    optimizeCatalogDatabase,
    type DiagnosticsExportReport,
    type HealthInfo,
    type SourceStatus,
} from "../api/client";
import {
    buttonStyle,
    cardStyle,
    ErrorBanner,
    formatBytes,
    monoStyle,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
} from "./inspector/shared";

function Diagnostics() {
    const [health, setHealth] = useState<HealthInfo | null>(null);
    const [source, setSource] = useState<SourceStatus | null>(null);
    const [report, setReport] = useState<DiagnosticsExportReport | null>(null);
    const [markdown, setMarkdown] = useState<string | null>(null);
    const [showMarkdown, setShowMarkdown] = useState(false);
    const [copied, setCopied] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [running, setRunning] = useState(false);
    const [loadingReport, setLoadingReport] = useState(false);
    const [optimizing, setOptimizing] = useState(false);
    const [optimizeNotice, setOptimizeNotice] = useState<string | null>(null);

    const runChecks = useCallback(async () => {
        setRunning(true);
        setError(null);
        // Load fast health + source checks immediately so UI renders in milliseconds
        const fastPromise = Promise.all([getHealth(), connectSource()])
            .then(([healthResult, sourceResult]) => {
                setHealth(healthResult);
                setSource(sourceResult);
            })
            .catch((err: unknown) => {
                setError(
                    err instanceof Error
                        ? err.message
                        : "Diagnostic check failed.",
                );
            });

        // Load heavier dbstat & aggregate report independently in parallel
        const reportPromise = FORCE_WASM
            ? Promise.resolve()
            : (() => {
                  setLoadingReport(true);
                  return getDiagnosticsExportMarkdown()
                      .then((diagResult) => {
                          setReport(diagResult.report);
                          setMarkdown(diagResult.markdown);
                      })
                      .catch(() => {})
                      .finally(() => setLoadingReport(false));
              })();

        await Promise.all([fastPromise, reportPromise]);
        setRunning(false);
    }, []);

    useEffect(() => {
        void runChecks();
    }, [runChecks]);

    const handleCopyMarkdown = async () => {
        if (!markdown) return;
        setShowMarkdown(true);
        try {
            await navigator.clipboard.writeText(markdown);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 2500);
        } catch {
            // Preview block below allows manual copy over non-HTTPS LAN origins
        }
    };

    const handleOptimize = async () => {
        setOptimizing(true);
        setOptimizeNotice(null);
        try {
            const res = await optimizeCatalogDatabase();
            setOptimizeNotice(
                `SQLite optimized (journal: ${res.journal_mode}, size: ${formatBytes(res.database_size_bytes)}).`,
            );
            await runChecks();
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "SQLite optimization failed.",
            );
        } finally {
            setOptimizing(false);
        }
    };

    const totalRows = report
        ? report.sqlite.tables.reduce((acc, t) => acc + t.rows, 0)
        : 0;

    return (
        <section style={{ maxWidth: "1220px" }}>
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "16px",
                    marginBottom: "24px",
                    flexWrap: "wrap",
                }}
            >
                <div>
                    <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                        Diagnostics
                    </h1>
                    <p
                        style={{
                            marginTop: "8px",
                            color: "var(--text-muted)",
                            fontSize: "14.5px",
                        }}
                    >
                        Live API &amp; source checks, runtime decoders, SQLite{" "}
                        <code style={monoStyle}>dbstat</code> table storage, and
                        privacy-safe diagnostic exports.
                    </p>
                </div>

                <button
                    type="button"
                    onClick={() => void runChecks()}
                    disabled={running}
                    style={{
                        ...buttonStyle,
                        padding: "9px 16px",
                        fontSize: "13.5px",
                        cursor: running ? "wait" : "pointer",
                    }}
                >
                    {running ? "Checking…" : "Re-run Checks"}
                </button>
            </div>

            {error && <ErrorBanner message={error} />}

            {/* Top Health & Runtime Grid */}
            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))",
                    gap: "14px",
                    marginBottom: "20px",
                }}
            >
                <div style={cardStyle}>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "8px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "15px" }}>
                            Backend API Health
                        </h2>
                        <StatusBadge
                            value={health?.status === "ok" ? "active" : "current"}
                            label={health?.status ?? "checking"}
                        />
                    </div>
                    <div style={{ fontSize: "13px", color: "var(--text-secondary)" }}>
                        Bilder{" "}
                        <strong>
                            v{report?.runtime.bilder_version ?? health?.version ?? "—"}
                        </strong>
                        {report
                            ? ` · Python ${report.runtime.python_version}`
                            : ""}
                    </div>
                    {report && (
                        <div
                            style={{
                                marginTop: "6px",
                                fontSize: "12px",
                                color: "var(--text-muted)",
                            }}
                        >
                            {report.runtime.platform_system}/
                            {report.runtime.platform_machine}
                            {report.runtime.cpu_count
                                ? ` · ${report.runtime.cpu_count} CPU(s)`
                                : ""}
                        </div>
                    )}
                </div>

                <div style={cardStyle}>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "8px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "15px" }}>
                            Source Connectivity
                        </h2>
                        <StatusBadge
                            value={
                                source
                                    ? source.connected
                                        ? "active"
                                        : "missing"
                                    : "current"
                            }
                            label={
                                source
                                    ? source.connected
                                        ? "connected"
                                        : "offline"
                                    : "checking"
                            }
                        />
                    </div>
                    <div
                        style={{
                            fontSize: "13px",
                            color: "var(--text-secondary)",
                            overflowWrap: "anywhere",
                        }}
                    >
                        {source?.message ?? "Verifying read-only photo mount…"}
                    </div>
                </div>

                <div style={cardStyle}>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "8px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "15px" }}>
                            Image &amp; Metadata Decoders
                        </h2>
                        <StatusBadge
                            value={
                                report?.runtime.heif_supported
                                    ? "active"
                                    : "current"
                            }
                            label={
                                report
                                    ? report.runtime.heif_supported
                                        ? "HEIF Ready"
                                        : "EXIF Only"
                                    : "—"
                            }
                        />
                    </div>
                    <div style={{ fontSize: "13px", color: "var(--text-secondary)" }}>
                        Pillow:{" "}
                        <strong>
                            {report
                                ? report.runtime.pillow_available
                                    ? "Enabled"
                                    : "Missing"
                                : "—"}
                        </strong>{" "}
                        · HEIC/HEIF preview:{" "}
                        <strong>
                            {report
                                ? report.runtime.heif_supported
                                    ? "Enabled"
                                    : "Install pillow-heif"
                                : "—"}
                        </strong>
                    </div>
                    <div
                        style={{
                            marginTop: "6px",
                            fontSize: "12px",
                            color: "var(--text-muted)",
                        }}
                    >
                        Pure-Python EXIF/GPS: JPEG, PNG, WebP, TIFF/RAW, HEIC, CR3, XMP
                    </div>
                </div>

                <div style={cardStyle}>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "8px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "15px" }}>
                            SQLite Engine
                        </h2>
                        <StatusBadge
                            value={
                                report?.sqlite.journal_mode.toLowerCase() === "wal"
                                    ? "active"
                                    : "current"
                            }
                            label={
                                report
                                    ? `journal: ${report.sqlite.journal_mode}`
                                    : "—"
                            }
                        />
                    </div>
                    <div style={{ fontSize: "13px", color: "var(--text-secondary)" }}>
                        SQLite{" "}
                        <strong>{report?.sqlite.sqlite_version ?? "—"}</strong>
                        {report
                            ? ` · ${Math.round(report.sqlite.total_kb).toLocaleString()} KB`
                            : ""}
                    </div>
                    {report && (
                        <div
                            style={{
                                marginTop: "6px",
                                fontSize: "12px",
                                color: "var(--text-muted)",
                            }}
                        >
                            {report.sqlite.page_count.toLocaleString()} pages ×{" "}
                            {report.sqlite.page_size_bytes.toLocaleString()} B ·{" "}
                            {report.sqlite.index_count} indexes
                        </div>
                    )}
                </div>
            </div>

            {/* Privacy-Safe Diagnostics Export & SQLite Maintenance */}
            {!FORCE_WASM && (
                <section style={{ ...cardStyle, marginBottom: "20px" }}>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "flex-start",
                            gap: "12px",
                            flexWrap: "wrap",
                            marginBottom: "10px",
                        }}
                    >
                        <div>
                            <h2 style={{ margin: 0, fontSize: "17px" }}>
                                Diagnostic Details Export &amp; SQLite Maintenance
                            </h2>
                            <p
                                style={{
                                    margin: "6px 0 0",
                                    fontSize: "13px",
                                    color: "var(--text-muted)",
                                    lineHeight: 1.5,
                                }}
                            >
                                Export runtime versions,{" "}
                                <code style={monoStyle}>dbstat</code> table
                                sizes, format/GPS/metadata coverage, and
                                preservation/analysis counts.{" "}
                                <strong style={{ color: "var(--text-primary)" }}>
                                    Strictly privacy-safe: zero filenames, paths,
                                    GPS coordinates, or personal metadata.
                                </strong>
                            </p>
                        </div>
                        <StatusBadge value="active" label="Privacy-Safe Export" />
                    </div>

                    <div
                        style={{
                            display: "flex",
                            gap: "10px",
                            flexWrap: "wrap",
                            alignItems: "center",
                            marginTop: "14px",
                        }}
                    >
                        <button
                            type="button"
                            disabled={!markdown}
                            onClick={() => void handleCopyMarkdown()}
                            style={{
                                ...buttonStyle,
                                background: "var(--accent)",
                                borderColor: "var(--accent)",
                                color: "#ffffff",
                                padding: "9px 16px",
                            }}
                        >
                            {copied
                                ? "✓ Copied Markdown Summary"
                                : "Copy Diagnostics (Markdown)"}
                        </button>

                        <a
                            href={getDiagnosticsExportJsonUrl()}
                            download
                            style={{
                                ...buttonStyle,
                                display: "inline-block",
                                textDecoration: "none",
                                padding: "9px 16px",
                            }}
                        >
                            Download Diagnostics (.json)
                        </a>

                        {markdown && (
                            <button
                                type="button"
                                onClick={() => setShowMarkdown((v) => !v)}
                                style={{ ...buttonStyle, padding: "9px 14px" }}
                            >
                                {showMarkdown ? "Hide Preview" : "Preview Markdown"}
                            </button>
                        )}

                        <button
                            type="button"
                            disabled={optimizing}
                            onClick={() => void handleOptimize()}
                            style={{
                                ...buttonStyle,
                                background: "var(--bg-subtle)",
                                padding: "9px 16px",
                                cursor: optimizing ? "wait" : "pointer",
                            }}
                        >
                            {optimizing
                                ? "Optimizing…"
                                : "Optimize SQLite & WAL Checkpoint"}
                        </button>
                    </div>

                    {optimizeNotice && (
                        <p
                            style={{
                                margin: "12px 0 0",
                                fontSize: "13px",
                                fontWeight: 600,
                                color: "var(--ok-fg)",
                            }}
                        >
                            {optimizeNotice}
                        </p>
                    )}

                    {showMarkdown && markdown && (
                        <pre
                            style={{
                                ...monoStyle,
                                margin: "14px 0 0",
                                padding: "14px 16px",
                                borderRadius: "8px",
                                background: "var(--bg-subtle)",
                                border: "1px solid var(--border)",
                                color: "var(--text-primary)",
                                fontSize: "12px",
                                overflowX: "auto",
                                maxHeight: "340px",
                                lineHeight: 1.5,
                            }}
                        >
                            {markdown}
                        </pre>
                    )}
                </section>
            )}

            {/* Archive Coverage Snapshot */}
            {!report && loadingReport && !FORCE_WASM && (
                <div
                    style={{
                        ...cardStyle,
                        marginBottom: "20px",
                        color: "var(--text-muted)",
                        fontSize: "13.5px",
                    }}
                >
                    Loading SQLite <code style={monoStyle}>dbstat</code> table
                    sizes and archive diagnostics…
                </div>
            )}

            {report && (
                <div
                    style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
                        gap: "12px",
                        marginBottom: "20px",
                    }}
                >
                    <DiagMetric
                        label="Active Photos"
                        value={report.archive.photos_active.toLocaleString()}
                        sub={`${report.archive.files_present.toLocaleString()} files · ${formatBytes(report.archive.total_archive_bytes)}`}
                    />
                    <DiagMetric
                        label="GPS Geotagged"
                        value={`${report.metadata.gps_percent}%`}
                        sub={`${report.metadata.photos_with_gps.toLocaleString()} geotagged · ${report.metadata.photos_with_conflicts.toLocaleString()} conflicts`}
                    />
                    <DiagMetric
                        label="Camera Models"
                        value={report.cameras_summary.distinct_normalized.toLocaleString()}
                        sub={`${report.cameras_summary.distinct_raw.toLocaleString()} raw EXIF · ${report.lenses_summary.distinct_total.toLocaleString()} lenses`}
                    />
                    <DiagMetric
                        label="Thumbnails & Analysis"
                        value={`${report.thumbnails.coverage_percent}% / ${report.analysis.coverage_percent}%`}
                        sub={`${formatBytes(report.thumbnails.total_bytes)} thumbs · ${report.analysis.fingerprinted_photos.toLocaleString()} pHash`}
                    />
                </div>
            )}

            {/* SQLite Embedded Structure (dbstat) */}
            {report && (
                <section style={tableCardStyle}>
                    <div
                        style={{
                            padding: "16px 20px",
                            borderBottom: "1px solid var(--border)",
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: "12px",
                            flexWrap: "wrap",
                        }}
                    >
                        <div>
                            <h2 style={{ margin: 0, fontSize: "16px" }}>
                                SQLite Embedded Structure (<code style={monoStyle}>dbstat</code>)
                            </h2>
                            <div
                                style={{
                                    marginTop: "4px",
                                    fontSize: "12.5px",
                                    color: "var(--text-muted)",
                                }}
                            >
                                {report.sqlite.tables.length} tables ·{" "}
                                {totalRows.toLocaleString()} total rows ·{" "}
                                {Math.round(report.sqlite.total_kb).toLocaleString()} KB (
                                {formatBytes(Math.round(report.sqlite.total_kb * 1024))}) ·
                                journal:{" "}
                                <code style={monoStyle}>
                                    {report.sqlite.journal_mode}
                                </code>
                            </div>
                        </div>
                    </div>

                    <table style={tableStyle}>
                        <thead>
                            <tr>
                                <th style={thStyle}>Table</th>
                                <th style={{ ...thStyle, textAlign: "right" }}>Rows</th>
                                <th style={{ ...thStyle, textAlign: "right" }}>Table KB</th>
                                <th style={{ ...thStyle, textAlign: "right" }}>Index KB</th>
                                <th style={{ ...thStyle, textAlign: "right" }}>Total KB</th>
                                <th style={thStyle}>Share</th>
                            </tr>
                        </thead>
                        <tbody>
                            {report.sqlite.tables.map((t) => (
                                <tr key={t.table} className="bilder-table-row">
                                    <td style={{ ...tdStyle, ...monoStyle, fontWeight: 600 }}>
                                        {t.table}
                                    </td>
                                    <td style={{ ...tdStyle, ...monoStyle, textAlign: "right" }}>
                                        {t.rows.toLocaleString()}
                                    </td>
                                    <td style={{ ...tdStyle, ...monoStyle, textAlign: "right" }}>
                                        {t.table_kb.toLocaleString()}
                                    </td>
                                    <td style={{ ...tdStyle, ...monoStyle, textAlign: "right" }}>
                                        {t.index_kb.toLocaleString()}
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            ...monoStyle,
                                            textAlign: "right",
                                            fontWeight: 700,
                                        }}
                                    >
                                        {t.total_kb.toLocaleString()}
                                    </td>
                                    <td style={{ ...tdStyle, minWidth: "150px" }}>
                                        <div
                                            style={{
                                                display: "flex",
                                                alignItems: "center",
                                                gap: "8px",
                                            }}
                                        >
                                            <div
                                                style={{
                                                    flex: 1,
                                                    height: "7px",
                                                    borderRadius: "999px",
                                                    background: "var(--bg-muted)",
                                                    overflow: "hidden",
                                                }}
                                            >
                                                <div
                                                    style={{
                                                        width: `${Math.max(t.share_percent > 0 ? 2 : 0, t.share_percent)}%`,
                                                        height: "100%",
                                                        background: "var(--accent)",
                                                    }}
                                                />
                                            </div>
                                            <span
                                                style={{
                                                    ...monoStyle,
                                                    fontSize: "11.5px",
                                                    color: "var(--text-muted)",
                                                    width: "42px",
                                                    textAlign: "right",
                                                }}
                                            >
                                                {t.share_percent.toFixed(1)}%
                                            </span>
                                        </div>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </section>
            )}
        </section>
    );
}

function DiagMetric({
    label,
    value,
    sub,
}: {
    label: string;
    value: string;
    sub: string;
}) {
    return (
        <div style={{ ...cardStyle, padding: "14px 16px" }}>
            <div
                style={{
                    fontSize: "11.5px",
                    fontWeight: 700,
                    textTransform: "uppercase",
                    letterSpacing: "0.05em",
                    color: "var(--text-muted)",
                }}
            >
                {label}
            </div>
            <div
                style={{
                    fontSize: "22px",
                    fontWeight: 700,
                    color: "var(--text-primary)",
                    marginTop: "4px",
                }}
            >
                {value}
            </div>
            <div
                style={{
                    fontSize: "12px",
                    color: "var(--text-muted)",
                    marginTop: "4px",
                }}
            >
                {sub}
            </div>
        </div>
    );
}

export default Diagnostics;
