import { useEffect, useState } from "react";

import {
    getArchiveStatistics,
    type ArchiveStatistics,
} from "../api/client";
import {
    cardStyle,
    EmptyState,
    ErrorBanner,
    formatBytes,
} from "./inspector/shared";

const MONTH_LABELS: Record<string, string> = {
    "01": "Jan",
    "02": "Feb",
    "03": "Mar",
    "04": "Apr",
    "05": "May",
    "06": "Jun",
    "07": "Jul",
    "08": "Aug",
    "09": "Sep",
    "10": "Oct",
    "11": "Nov",
    "12": "Dec",
};

function HorizontalBarList({
    items,
    color = "#2563eb",
    emptyText = "No data available yet.",
}: {
    items: Array<{ label: string; count: number; extra?: string }>;
    color?: string;
    emptyText?: string;
}) {
    const nonZero = items.filter((i) => i.count > 0);
    if (nonZero.length === 0) {
        return <p style={{ color: "#94a3b8", fontSize: "13px", margin: 0 }}>{emptyText}</p>;
    }
    const maxVal = Math.max(1, ...nonZero.map((i) => i.count));
    const totalVal = nonZero.reduce((acc, i) => acc + i.count, 0);

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            {nonZero.map((item) => {
                const widthPct = Math.max(2, (item.count / maxVal) * 100);
                const sharePct =
                    totalVal > 0
                        ? ((item.count / totalVal) * 100).toFixed(1)
                        : "0.0";
                return (
                    <div key={item.label} style={{ fontSize: "13px" }}>
                        <div
                            style={{
                                display: "flex",
                                justifyContent: "space-between",
                                gap: "10px",
                                marginBottom: "3px",
                            }}
                        >
                            <span
                                style={{
                                    color: "#0f172a",
                                    fontWeight: 600,
                                    overflow: "hidden",
                                    textOverflow: "ellipsis",
                                    whiteSpace: "nowrap",
                                }}
                                title={item.label}
                            >
                                {item.label}
                            </span>
                            <span
                                style={{
                                    color: "#475569",
                                    whiteSpace: "nowrap",
                                    fontFamily:
                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                    fontSize: "12px",
                                }}
                            >
                                {item.count.toLocaleString()} ({sharePct}%)
                                {item.extra ? ` · ${item.extra}` : ""}
                            </span>
                        </div>
                        <div
                            style={{
                                height: "7px",
                                borderRadius: "999px",
                                background: "#f1f5f9",
                                overflow: "hidden",
                            }}
                        >
                            <div
                                style={{
                                    width: `${widthPct}%`,
                                    height: "100%",
                                    background: color,
                                    borderRadius: "999px",
                                }}
                            />
                        </div>
                    </div>
                );
            })}
        </div>
    );
}

function StatTile({
    label,
    value,
    sub,
}: {
    label: string;
    value: string;
    sub: string;
}) {
    return (
        <div style={{ ...cardStyle, padding: "16px 18px" }}>
            <div
                style={{
                    fontSize: "11.5px",
                    fontWeight: 700,
                    textTransform: "uppercase",
                    letterSpacing: "0.05em",
                    color: "#64748b",
                }}
            >
                {label}
            </div>
            <div
                style={{
                    fontSize: "24px",
                    fontWeight: 700,
                    color: "#0f172a",
                    marginTop: "6px",
                }}
            >
                {value}
            </div>
            <div style={{ fontSize: "12px", color: "#64748b", marginTop: "4px" }}>
                {sub}
            </div>
        </div>
    );
}

function Statistics() {
    const [stats, setStats] = useState<ArchiveStatistics | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getArchiveStatistics()
            .then((data) => {
                if (active) {
                    setError(null);
                    setStats(data);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load archive statistics.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, []);

    return (
        <section style={{ maxWidth: "1220px" }}>
            <div style={{ marginBottom: "22px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    Statistics
                </h1>
                <p
                    style={{
                        marginTop: "8px",
                        color: "#64748b",
                        fontSize: "14.5px",
                    }}
                >
                    Archive-wide analytics across storage, SQLite catalogue,
                    cached thumbnails, cameras, lenses, formats, geolocation,
                    and seasonality.
                </p>
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !stats && (
                <p style={{ color: "#64748b" }}>Computing statistics…</p>
            )}

            {!error && stats && stats.archive.photos_total === 0 && (
                <EmptyState message="No photos cataloged yet. Scan a folder under Browse to populate statistics." />
            )}

            {!error && stats && stats.archive.photos_total > 0 && (
                <div
                    style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: "20px",
                    }}
                >
                    {/* Top KPI Summary Grid */}
                    <div
                        style={{
                            display: "grid",
                            gridTemplateColumns:
                                "repeat(auto-fit, minmax(210px, 1fr))",
                            gap: "14px",
                        }}
                    >
                        <StatTile
                            label="Logical Photos"
                            value={stats.archive.photos_active.toLocaleString()}
                            sub={`${stats.archive.files_present.toLocaleString()} present files · ${stats.archive.exact_duplicate_files.toLocaleString()} exact dup(s)`}
                        />
                        <StatTile
                            label="Archive Size"
                            value={formatBytes(stats.archive.total_archive_bytes)}
                            sub={`Avg ${formatBytes(stats.archive.avg_file_bytes)} / file · ${stats.archive.year_span_count} year(s)`}
                        />
                        <StatTile
                            label="SQLite Catalogue DB"
                            value={`${Math.round(stats.archive.database_size_bytes / 1024).toLocaleString()} KB`}
                            sub={`${formatBytes(stats.archive.database_size_bytes)} · ${stats.metadata.observations.toLocaleString()} metadata obs.`}
                        />
                        <StatTile
                            label="Cached Thumbnails"
                            value={stats.thumbnails.grid_thumb_count.toLocaleString()}
                            sub={`${stats.thumbnails.coverage_percent}% of photos · ${formatBytes(stats.thumbnails.total_bytes)} (${stats.thumbnails.file_count.toLocaleString()} total ${stats.thumbnails.format.toUpperCase()})`}
                        />
                        <StatTile
                            label="GPS Geotagged"
                            value={stats.metadata.photos_with_gps.toLocaleString()}
                            sub={`${stats.metadata.gps_percent}% of archive · ${stats.metadata.photos_with_conflicts.toLocaleString()} metadata conflict(s)`}
                        />
                        <StatTile
                            label="Perceptual Analysis"
                            value={`${stats.analysis.coverage_percent}%`}
                            sub={`${stats.analysis.fingerprinted_photos.toLocaleString()} fingerprinted · ${(stats.analysis.proposals_by_status.pending ?? 0).toLocaleString()} pending proposal(s)`}
                        />
                        <StatTile
                            label="Capture Span"
                            value={
                                stats.archive.oldest_captured_at &&
                                stats.archive.newest_captured_at
                                    ? `${stats.archive.oldest_captured_at.slice(0, 4)}–${stats.archive.newest_captured_at.slice(0, 4)}`
                                    : "—"
                            }
                            sub={
                                stats.archive.oldest_captured_at
                                    ? `Oldest: ${stats.archive.oldest_captured_at.slice(0, 10)}`
                                    : "No dated photos"
                            }
                        />
                        <StatTile
                            label="Curation"
                            value={`${stats.curation.collections} albums`}
                            sub={`${stats.curation.tags} tag(s) · ${stats.curation.people} people · ${stats.curation.manual_overrides} override(s)`}
                        />
                    </div>

                    {/* Seasonality (Jan–Dec across all years) + Date Provenance */}
                    <div
                        style={{
                            display: "grid",
                            gridTemplateColumns:
                                "repeat(auto-fit, minmax(340px, 1fr))",
                            gap: "16px",
                        }}
                    >
                        <section style={cardStyle}>
                            <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                                Seasonality (Photos by Month of Year)
                            </h2>
                            {(() => {
                                const maxMo = Math.max(
                                    1,
                                    ...stats.months_seasonality.map(
                                        (m) => m.count,
                                    ),
                                );
                                return (
                                    <>
                                        <div
                                            style={{
                                                display: "grid",
                                                gridTemplateColumns:
                                                    "repeat(12, minmax(0, 1fr))",
                                                gap: "6px",
                                                alignItems: "end",
                                                height: "120px",
                                                borderBottom:
                                                    "1px solid #e2e8f0",
                                                paddingTop: "10px",
                                            }}
                                        >
                                            {stats.months_seasonality.map(
                                                (m) => {
                                                    const pct =
                                                        m.count > 0
                                                            ? Math.max(
                                                                  6,
                                                                  (m.count /
                                                                      maxMo) *
                                                                      82,
                                                              )
                                                            : 0;
                                                    return (
                                                        <div
                                                            key={m.month}
                                                            title={`${MONTH_LABELS[m.month]}: ${m.count.toLocaleString()} photo(s)`}
                                                            style={{
                                                                height: "100%",
                                                                display: "flex",
                                                                flexDirection:
                                                                    "column",
                                                                justifyContent:
                                                                    "flex-end",
                                                                alignItems:
                                                                    "center",
                                                            }}
                                                        >
                                                            {m.count > 0 && (
                                                                <span
                                                                    style={{
                                                                        fontSize:
                                                                            "10px",
                                                                        color: "#64748b",
                                                                        marginBottom:
                                                                            "2px",
                                                                    }}
                                                                >
                                                                    {m.count >=
                                                                    1000
                                                                        ? `${(m.count / 1000).toFixed(1)}k`
                                                                        : m.count}
                                                                </span>
                                                            )}
                                                            <div
                                                                style={{
                                                                    width: "100%",
                                                                    maxWidth:
                                                                        "32px",
                                                                    height: `${pct}%`,
                                                                    borderRadius:
                                                                        "4px 4px 0 0",
                                                                    background:
                                                                        "#0ea5e9",
                                                                }}
                                                            />
                                                        </div>
                                                    );
                                                },
                                            )}
                                        </div>
                                        <div
                                            style={{
                                                display: "grid",
                                                gridTemplateColumns:
                                                    "repeat(12, minmax(0, 1fr))",
                                                gap: "6px",
                                                textAlign: "center",
                                                fontSize: "11px",
                                                color: "#64748b",
                                                marginTop: "6px",
                                            }}
                                        >
                                            {stats.months_seasonality.map(
                                                (m) => (
                                                    <div key={m.month}>
                                                        {MONTH_LABELS[m.month]}
                                                    </div>
                                                ),
                                            )}
                                        </div>
                                    </>
                                );
                            })()}
                        </section>

                        <section style={cardStyle}>
                            <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                                Capture Date Provenance &amp; Non-Photo Findings
                            </h2>
                            <HorizontalBarList
                                color="#0f766e"
                                items={[
                                    {
                                        label: "Camera EXIF / XMP / Manual Date",
                                        count: stats.metadata.date_sources
                                            .camera_or_manual,
                                    },
                                    {
                                        label: "Filesystem mtime Fallback Only",
                                        count: stats.metadata.date_sources
                                            .filesystem_only,
                                    },
                                    {
                                        label: "Undated Photos",
                                        count: stats.metadata.date_sources
                                            .undated,
                                    },
                                ]}
                            />
                            {stats.findings_by_classification.length > 0 && (
                                <div
                                    style={{
                                        marginTop: "16px",
                                        paddingTop: "12px",
                                        borderTop: "1px solid #f1f5f9",
                                    }}
                                >
                                    <div
                                        style={{
                                            fontSize: "12px",
                                            fontWeight: 700,
                                            color: "#64748b",
                                            marginBottom: "8px",
                                            textTransform: "uppercase",
                                        }}
                                    >
                                        Non-Photo Findings
                                    </div>
                                    <HorizontalBarList
                                        color="#64748b"
                                        items={stats.findings_by_classification.map(
                                            (f) => ({
                                                label: f.classification,
                                                count: f.count,
                                            }),
                                        )}
                                    />
                                </div>
                            )}
                        </section>
                    </div>

                    {/* Cameras & Lenses */}
                    <div
                        style={{
                            display: "grid",
                            gridTemplateColumns:
                                "repeat(auto-fit, minmax(340px, 1fr))",
                            gap: "16px",
                        }}
                    >
                        <section style={cardStyle}>
                            <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                                Top Camera Models ({stats.cameras.length})
                            </h2>
                            <HorizontalBarList
                                color="#2563eb"
                                emptyText="No camera EXIF models extracted yet."
                                items={stats.cameras.map((c) => ({
                                    label: c.name,
                                    count: c.count,
                                }))}
                            />
                        </section>

                        <section style={cardStyle}>
                            <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                                Top Lenses ({stats.lenses.length})
                            </h2>
                            <HorizontalBarList
                                color="#7c3aed"
                                emptyText="No lens EXIF metadata extracted yet."
                                items={stats.lenses.map((l) => ({
                                    label: l.name,
                                    count: l.count,
                                }))}
                            />
                        </section>
                    </div>

                    {/* Formats & Exposure Insights */}
                    <div
                        style={{
                            display: "grid",
                            gridTemplateColumns:
                                "repeat(auto-fit, minmax(300px, 1fr))",
                            gap: "16px",
                        }}
                    >
                        <section style={cardStyle}>
                            <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                                File Formats &amp; Storage
                            </h2>
                            <HorizontalBarList
                                color="#0284c7"
                                items={stats.formats.map((f) => ({
                                    label: f.format,
                                    count: f.count,
                                    extra: formatBytes(f.total_bytes),
                                }))}
                            />
                        </section>

                        <section style={cardStyle}>
                            <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                                Focal Length Distribution
                            </h2>
                            <HorizontalBarList
                                color="#059669"
                                emptyText="No focal length EXIF data yet."
                                items={stats.exposure.focal_length}
                            />
                        </section>

                        <section style={cardStyle}>
                            <h2 style={{ margin: "0 0 14px", fontSize: "16px" }}>
                                ISO &amp; Aperture Distribution
                            </h2>
                            <HorizontalBarList
                                color="#d97706"
                                emptyText="No ISO EXIF data yet."
                                items={stats.exposure.iso}
                            />
                            <div
                                style={{
                                    marginTop: "14px",
                                    paddingTop: "12px",
                                    borderTop: "1px solid #f1f5f9",
                                }}
                            >
                                <HorizontalBarList
                                    color="#db2777"
                                    emptyText="No aperture EXIF data yet."
                                    items={stats.exposure.aperture}
                                />
                            </div>
                        </section>
                    </div>
                </div>
            )}
        </section>
    );
}

export default Statistics;
