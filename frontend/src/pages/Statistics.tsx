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
    columns = 1,
    totalDenominator,
    onItemClick,
}: {
    items: Array<{
        label: string;
        count: number;
        extra?: string;
        tooltip?: string;
        clickValue?: string;
    }>;
    color?: string;
    emptyText?: string;
    columns?: 1 | 2 | 3;
    totalDenominator?: number;
    onItemClick?: (clickValue: string) => void;
}) {
    const nonZero = items.filter((i) => i.count > 0);
    if (nonZero.length === 0) {
        return <p style={{ color: "#94a3b8", fontSize: "13px", margin: 0 }}>{emptyText}</p>;
    }
    const maxVal = Math.max(1, ...nonZero.map((i) => i.count));
    const totalVal =
        totalDenominator && totalDenominator > 0
            ? totalDenominator
            : nonZero.reduce((acc, i) => acc + i.count, 0);

    return (
        <div
            style={
                columns > 1
                    ? {
                          display: "grid",
                          gridTemplateColumns: `repeat(auto-fill, minmax(${columns === 3 ? "250px" : "300px"}, 1fr))`,
                          gap: "10px 18px",
                      }
                    : { display: "flex", flexDirection: "column", gap: "8px" }
            }
        >
            {nonZero.map((item) => {
                const widthPct = Math.max(2, (item.count / maxVal) * 100);
                const sharePct =
                    totalVal > 0
                        ? ((item.count / totalVal) * 100).toFixed(1)
                        : "0.0";
                const clickable = Boolean(onItemClick && item.clickValue);
                return (
                    <div
                        key={item.label}
                        onClick={
                            clickable
                                ? () => onItemClick?.(item.clickValue!)
                                : undefined
                        }
                        style={{
                            fontSize: "13px",
                            cursor: clickable ? "pointer" : "default",
                        }}
                        title={
                            item.tooltip
                                ? `${item.tooltip}${clickable ? " (click to search)" : ""}`
                                : clickable
                                  ? `${item.label} — click to filter in Search`
                                  : item.label
                        }
                    >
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
                                    color: clickable ? "var(--link)" : "var(--text-primary)",
                                    fontWeight: 600,
                                    overflow: "hidden",
                                    textOverflow: "ellipsis",
                                    whiteSpace: "nowrap",
                                }}
                            >
                                {item.label}
                            </span>
                            <span
                                style={{
                                    color: "var(--text-secondary)",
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
                                background: "var(--bg-muted)",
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
                    color: "var(--text-muted)",
                }}
            >
                {label}
            </div>
            <div
                style={{
                    fontSize: "24px",
                    fontWeight: 700,
                    color: "var(--text-primary)",
                    marginTop: "6px",
                }}
            >
                {value}
            </div>
            <div style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "4px" }}>
                {sub}
            </div>
        </div>
    );
}

function Statistics() {
    const [stats, setStats] = useState<ArchiveStatistics | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [showAllCameras, setShowAllCameras] = useState(false);
    const [showAllLenses, setShowAllLenses] = useState(false);
    const [cameraFilter, setCameraFilter] = useState("");

    const jumpToSearch = (params: Record<string, string>) => {
        const qs = new URLSearchParams(params).toString();
        window.location.hash = `#/search?${qs}`;
    };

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
                        color: "var(--text-muted)",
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
                <p style={{ color: "var(--text-muted)" }}>Computing statistics…</p>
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
                                                                        color: "var(--text-muted)",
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
                                                color: "var(--text-muted)",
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
                                        borderTop: "1px solid var(--border-subtle)",
                                    }}
                                >
                                    <div
                                        style={{
                                            fontSize: "12px",
                                            fontWeight: 700,
                                            color: "var(--text-muted)",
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
                    {(() => {
                        const totalCamModels =
                            stats.cameras_total_distinct ?? stats.cameras.length;
                        const totalRawCamModels =
                            stats.cameras_total_raw_distinct ?? totalCamModels;
                        const allCams = stats.cameras_all ?? stats.cameras;
                        const filteredCams = cameraFilter.trim()
                            ? allCams.filter((c) =>
                                  c.name
                                      .toLowerCase()
                                      .includes(cameraFilter.trim().toLowerCase()),
                              )
                            : showAllCameras
                              ? allCams
                              : stats.cameras;
                        const totalCamPhotos = allCams.reduce(
                            (acc, c) => acc + c.count,
                            0,
                        );

                        const totalLenses =
                            stats.lenses_total_distinct ?? stats.lenses.length;
                        const allLenses = stats.lenses_all ?? stats.lenses;
                        const shownLenses = showAllLenses
                            ? allLenses
                            : stats.lenses;
                        const totalLensPhotos = allLenses.reduce(
                            (acc, l) => acc + l.count,
                            0,
                        );

                        return (
                            <>
                                <section style={cardStyle}>
                                    <div
                                        style={{
                                            display: "flex",
                                            justifyContent: "space-between",
                                            alignItems: "center",
                                            gap: "12px",
                                            flexWrap: "wrap",
                                            marginBottom: "14px",
                                        }}
                                    >
                                        <div>
                                            <h2 style={{ margin: 0, fontSize: "16px" }}>
                                                {showAllCameras || cameraFilter.trim()
                                                    ? `Camera Models (${filteredCams.length} of ${totalCamModels.toLocaleString()})`
                                                    : `Top ${stats.cameras.length} of ${totalCamModels.toLocaleString()} Camera Models`}
                                            </h2>
                                            <div style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "2px" }}>
                                                {totalRawCamModels > totalCamModels
                                                    ? `${totalCamModels.toLocaleString()} normalized models (merged from ${totalRawCamModels.toLocaleString()} raw EXIF strings) · click any camera to search`
                                                    : "Click any camera model to filter photos in Search"}
                                            </div>
                                        </div>
                                        {totalCamModels > stats.cameras.length && (
                                            <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                                                <input
                                                    type="search"
                                                    value={cameraFilter}
                                                    onChange={(e) => setCameraFilter(e.target.value)}
                                                    placeholder="Filter cameras…"
                                                    style={{
                                                        padding: "5px 10px",
                                                        borderRadius: "6px",
                                                        border: "1px solid var(--border-strong)",
                                                        fontSize: "12.5px",
                                                        width: "160px",
                                                    }}
                                                />
                                                <button
                                                    type="button"
                                                    onClick={() => setShowAllCameras((v) => !v)}
                                                    style={{
                                                        padding: "5px 11px",
                                                        borderRadius: "6px",
                                                        border: "1px solid var(--border-strong)",
                                                        background: "var(--bg-surface)",
                                                        color: "var(--link)",
                                                        fontWeight: 600,
                                                        fontSize: "12.5px",
                                                        cursor: "pointer",
                                                    }}
                                                >
                                                    {showAllCameras
                                                        ? "Show Top 25"
                                                        : `Show All (${totalCamModels.toLocaleString()})`}
                                                </button>
                                            </div>
                                        )}
                                    </div>
                                    <HorizontalBarList
                                        color="#2563eb"
                                        columns={showAllCameras || filteredCams.length > 15 ? 3 : 2}
                                        totalDenominator={totalCamPhotos}
                                        emptyText="No camera EXIF models extracted yet."
                                        onItemClick={(val) => jumpToSearch({ camera: val })}
                                        items={filteredCams.map((c) => ({
                                            label: c.name,
                                            count: c.count,
                                            tooltip: c.raw_names?.join(" / "),
                                            clickValue: c.raw_names?.[0] ?? c.name,
                                        }))}
                                    />
                                </section>

                                <section style={cardStyle}>
                                    <div
                                        style={{
                                            display: "flex",
                                            justifyContent: "space-between",
                                            alignItems: "center",
                                            gap: "12px",
                                            flexWrap: "wrap",
                                            marginBottom: "14px",
                                        }}
                                    >
                                        <h2 style={{ margin: 0, fontSize: "16px" }}>
                                            {showAllLenses
                                                ? `All Lenses (${shownLenses.length} of ${totalLenses.toLocaleString()})`
                                                : `Top ${stats.lenses.length} of ${totalLenses.toLocaleString()} Lenses`}
                                        </h2>
                                        {totalLenses > stats.lenses.length && (
                                            <button
                                                type="button"
                                                onClick={() => setShowAllLenses((v) => !v)}
                                                style={{
                                                    padding: "5px 11px",
                                                    borderRadius: "6px",
                                                    border: "1px solid var(--border-strong)",
                                                    background: "var(--bg-surface)",
                                                    color: "var(--purple-fg)",
                                                    fontWeight: 600,
                                                    fontSize: "12.5px",
                                                    cursor: "pointer",
                                                }}
                                            >
                                                {showAllLenses
                                                    ? "Show Top 20"
                                                    : `Show All (${totalLenses.toLocaleString()})`}
                                            </button>
                                        )}
                                    </div>
                                    <HorizontalBarList
                                        color="#7c3aed"
                                        columns={shownLenses.length > 12 ? 2 : 1}
                                        totalDenominator={totalLensPhotos}
                                        emptyText="No lens EXIF metadata extracted yet."
                                        items={shownLenses.map((l) => ({
                                            label: l.name,
                                            count: l.count,
                                        }))}
                                    />
                                </section>
                            </>
                        );
                    })()}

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
                                File Formats &amp; Storage ({stats.formats.length})
                            </h2>
                            <HorizontalBarList
                                color="#0284c7"
                                onItemClick={(val) => jumpToSearch({ format: val })}
                                items={stats.formats.map((f) => ({
                                    label: f.format,
                                    count: f.count,
                                    extra: formatBytes(f.total_bytes),
                                    clickValue: f.format.toLowerCase(),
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
                                    borderTop: "1px solid var(--border-subtle)",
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
