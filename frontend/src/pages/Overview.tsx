import { useCallback, useEffect, useState } from "react";

import {
    FORCE_WASM,
    getOverview,
    type Overview as OverviewData,
} from "../api/client";
import {
    getOverviewHighlights,
    getPhotoPreviewUrl,
    type OverviewHighlights,
    type PhotoCardItem,
} from "../api/collections";
import type { SectionId } from "../layouts/AppLayout";

interface OverviewProps {
    onNavigate?: (section: SectionId) => void;
}

function formatSize(bytes: number): string {
    if (bytes >= 1024 * 1024 * 1024) {
        return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
    }
    if (bytes >= 1024 * 1024) {
        return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    }
    if (bytes >= 1024) {
        return `${Math.round(bytes / 1024).toLocaleString()} KB`;
    }
    return `${bytes} B`;
}

function formatMonthDayLabel(mmdd: string): string {
    const [mStr, dStr] = mmdd.split("-");
    const months = [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ];
    const mIdx = Number(mStr) - 1;
    const day = Number(dStr);
    if (mIdx >= 0 && mIdx < 12 && day >= 1 && day <= 31) {
        return `${months[mIdx]} ${day}`;
    }
    return mmdd;
}

function Overview({ onNavigate }: OverviewProps) {
    const [data, setData] = useState<OverviewData | null>(null);
    const [highlights, setHighlights] = useState<OverviewHighlights | null>(
        null,
    );
    const [error, setError] = useState<string | null>(null);
    const [searchQuery, setSearchQuery] = useState("");
    const [shuffling, setShuffling] = useState(false);
    const [lightboxPhoto, setLightboxPhoto] = useState<PhotoCardItem | null>(
        null,
    );

    const nav = useCallback(
        (section: SectionId, query?: string) => {
            if (query) {
                window.location.hash = `#/${section}?${query}`;
                return;
            }
            if (onNavigate) {
                onNavigate(section);
            } else {
                window.location.hash = `#/${section}`;
            }
        },
        [onNavigate],
    );

    const loadHighlights = useCallback(async () => {
        if (FORCE_WASM) return;
        try {
            const hl = await getOverviewHighlights(12);
            setHighlights(hl);
        } catch {
            // Non-fatal: Overview still renders catalogue counts even if highlights fail.
        }
    }, []);

    useEffect(() => {
        let active = true;
        getOverview()
            .then((ov) => {
                if (active) setData(ov);
            })
            .catch((err: unknown) => {
                if (!active) return;
                setError(
                    err instanceof Error
                        ? err.message
                        : "Could not load the catalogue overview.",
                );
            });
        void loadHighlights();
        return () => {
            active = false;
        };
    }, [loadHighlights]);

    useEffect(() => {
        if (!lightboxPhoto) return;
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "Escape") setLightboxPhoto(null);
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [lightboxPhoto]);

    const handleShuffle = async () => {
        setShuffling(true);
        try {
            const hl = await getOverviewHighlights(12);
            setHighlights(hl);
        } finally {
            setShuffling(false);
        }
    };

    const handleQuickSearch = (e: React.FormEvent) => {
        e.preventDefault();
        const trimmed = searchQuery.trim();
        if (!trimmed) {
            nav("search");
            return;
        }
        if (/^(19|20)\d{2}$/.test(trimmed)) {
            nav("search", `year=${encodeURIComponent(trimmed)}`);
        } else {
            nav("search", `q=${encodeURIComponent(trimmed)}`);
        }
    };

    if (error) {
        return (
            <section>
                <h1>Overview</h1>
                <div
                    style={{
                        padding: "16px",
                        borderRadius: "8px",
                        background: "var(--err-bg)",
                        color: "var(--err-fg)",
                        marginTop: "24px",
                    }}
                >
                    <strong>Could not connect to Bilder.</strong>
                    <p style={{ marginBottom: 0 }}>{error}</p>
                </div>
            </section>
        );
    }

    if (!data) {
        return (
            <section>
                <h1>Overview</h1>
                <p style={{ color: "var(--text-muted)" }}>
                    Loading your photo archive…
                </p>
            </section>
        );
    }

    const { counts, latest_scan } = data;
    const isPhase2 = data.schema === "phase2";
    const health = highlights?.health;
    const totalPhotos = health?.active_photos ?? counts.photos ?? 0;
    const yearSpan =
        health?.oldest_captured_at && health?.newest_captured_at
            ? `${health.oldest_captured_at.slice(0, 4)}–${health.newest_captured_at.slice(0, 4)}`
            : null;

    return (
        <section style={{ maxWidth: "1260px" }}>
            {/* Warm Welcome Hero + Global Quick Search */}
            <div
                className="bilder-hero-card"
                style={{
                    background:
                        "linear-gradient(135deg, #0f172a 0%, #1e3a8a 58%, #0369a1 100%)",
                    color: "#f8fafc",
                    borderRadius: "16px",
                    padding: "28px 30px",
                    marginBottom: "24px",
                    boxShadow: "0 10px 28px rgba(15, 23, 42, 0.14)",
                }}
            >
                <div
                    style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "flex-start",
                        gap: "18px",
                        flexWrap: "wrap",
                    }}
                >
                    <div>
                        <h1
                            style={{
                                margin: 0,
                                fontSize: "30px",
                                lineHeight: 1.15,
                                fontWeight: 800,
                                letterSpacing: "-0.02em",
                                color: "#ffffff",
                            }}
                        >
                            Your Photo Archive
                        </h1>
                        <p
                            style={{
                                margin: "8px 0 0",
                                color: "#cbd5e1",
                                fontSize: "14.5px",
                            }}
                        >
                            {totalPhotos > 0 ? (
                                <>
                                    <strong style={{ color: "#ffffff" }}>
                                        {totalPhotos.toLocaleString()}
                                    </strong>{" "}
                                    logical photos safely cataloged
                                    {yearSpan ? ` spanning ${yearSpan}` : ""} ·
                                    read-only NAS archive &amp; approval-gated
                                    preservation.
                                </>
                            ) : (
                                "Self-hosted, preservation-first photo catalogue. Connect and scan your photo archive under Browse to begin."
                            )}
                        </p>
                    </div>

                    <div
                        style={{
                            display: "flex",
                            gap: "8px",
                            flexWrap: "wrap",
                        }}
                    >
                        {(
                            [
                                ["timeline", "Timeline"],
                                ["map", "Map"],
                                ["collections", "Collections"],
                                ["browse", "Browse NAS"],
                            ] as const
                        ).map(([sec, label]) => (
                            <button
                                key={sec}
                                type="button"
                                onClick={() => nav(sec)}
                                style={{
                                    padding: "7px 13px",
                                    borderRadius: "999px",
                                    border: "1px solid rgba(255,255,255,0.22)",
                                    background: "rgba(255,255,255,0.12)",
                                    color: "#ffffff",
                                    fontSize: "12.5px",
                                    fontWeight: 600,
                                    cursor: "pointer",
                                }}
                            >
                                {label}
                            </button>
                        ))}
                    </div>
                </div>

                {!FORCE_WASM && totalPhotos > 0 && (
                    <form
                        onSubmit={handleQuickSearch}
                        style={{
                            marginTop: "18px",
                            display: "flex",
                            gap: "10px",
                            maxWidth: "660px",
                        }}
                    >
                        <input
                            type="search"
                            value={searchQuery}
                            onChange={(e) => setSearchQuery(e.target.value)}
                            placeholder="Quick search by year (e.g. 2024), filename, camera, tag, or person…"
                            aria-label="Quick search photo archive"
                            style={{
                                flex: 1,
                                padding: "11px 15px",
                                borderRadius: "10px",
                                border: "1px solid rgba(255,255,255,0.25)",
                                background: "rgba(255,255,255,0.96)",
                                color: "#0f172a",
                                fontSize: "14px",
                                outline: "none",
                            }}
                        />
                        <button
                            type="submit"
                            style={{
                                padding: "11px 18px",
                                borderRadius: "10px",
                                border: "none",
                                background: "#38bdf8",
                                color: "#0f172a",
                                fontWeight: 700,
                                fontSize: "14px",
                                cursor: "pointer",
                                whiteSpace: "nowrap",
                            }}
                        >
                            Search
                        </button>
                    </form>
                )}
            </div>

            {/* Empty-Catalogue Onboarding */}
            {totalPhotos === 0 && (
                <div
                    className="bilder-card"
                    style={{
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border)",
                        borderRadius: "12px",
                        padding: "24px",
                        marginBottom: "24px",
                    }}
                >
                    <h2 style={{ margin: "0 0 8px", fontSize: "18px" }}>
                        Get Started in 3 Safe Steps
                    </h2>
                    <ol
                        style={{
                            margin: "0 0 16px",
                            paddingLeft: "20px",
                            color: "var(--text-secondary)",
                            lineHeight: 1.7,
                            fontSize: "14px",
                        }}
                    >
                        <li>
                            Open <strong>Browse</strong> to verify your
                            read-only NAS / local photo folder connection.
                        </li>
                        <li>
                            Start a <strong>read-only scan</strong> on one test
                            folder or your full archive (original files are
                            never modified).
                        </li>
                        <li>
                            Return here to explore <strong>On This Day</strong>{" "}
                            memories, <strong>Timeline</strong>,{" "}
                            <strong>GPS Map</strong>,{" "}
                            <strong>Statistics</strong>, and{" "}
                            <strong>Preservation</strong>.
                        </li>
                    </ol>
                    <button
                        type="button"
                        onClick={() => nav("browse")}
                        style={{
                            padding: "9px 16px",
                            borderRadius: "8px",
                            border: "none",
                            background: "#2563eb",
                            color: "#ffffff",
                            fontWeight: 600,
                            cursor: "pointer",
                        }}
                    >
                        Open Browse →
                    </button>
                </div>
            )}

            {/* Archive Health & Quick Actions Strip */}
            {isPhase2 && health && totalPhotos > 0 && (
                <div
                    style={{
                        display: "grid",
                        gridTemplateColumns:
                            "repeat(auto-fit, minmax(220px, 1fr))",
                        gap: "14px",
                        marginBottom: "26px",
                    }}
                >
                    <HealthActionCard
                        title="Preservation"
                        metric={`${health.active_photos.toLocaleString()} preserved`}
                        detail={
                            health.pending_preservation > 0
                                ? `${health.pending_preservation.toLocaleString()} recommendation(s) awaiting review`
                                : health.missing_photos > 0
                                  ? `${health.missing_photos.toLocaleString()} missing photo(s)`
                                  : `${health.present_files.toLocaleString()} tracked files · healthy`
                        }
                        accent={
                            health.pending_preservation > 0
                                ? "#d97706"
                                : "#059669"
                        }
                        onClick={() => nav("preservation")}
                    />
                    <HealthActionCard
                        title="Locations & Metadata"
                        metric={`${health.gps_percent}% geotagged`}
                        detail={`${health.gps_photos.toLocaleString()} on map · ${health.conflict_photos.toLocaleString()} conflict(s)`}
                        accent="#0284c7"
                        onClick={() => nav("map")}
                    />
                    <HealthActionCard
                        title="Perceptual Analysis"
                        metric={`${health.analysis_percent}% analyzed`}
                        detail={
                            health.pending_proposals > 0
                                ? `${health.pending_proposals.toLocaleString()} proposal(s) to review`
                                : `${health.fingerprinted_photos.toLocaleString()} fingerprinted`
                        }
                        accent="#7c3aed"
                        onClick={() => nav("analysis")}
                    />
                    <HealthActionCard
                        title="Catalogue & Backup"
                        metric={
                            health.database_size_bytes > 0
                                ? formatSize(health.database_size_bytes)
                                : `${counts.file_versions.toLocaleString()} versions`
                        }
                        detail={`${health.collections} albums · ${health.tags} tags · ${health.people} people`}
                        accent="#2563eb"
                        onClick={() => nav("system")}
                    />
                </div>
            )}

            {/* On This Day Memories Strip */}
            {highlights && highlights.on_this_day.length > 0 && (
                <PhotoHighlightStrip
                    title={
                        highlights.on_this_day_window === "exact"
                            ? `On This Day · ${formatMonthDayLabel(highlights.month_day)}`
                            : `Memories Around ${formatMonthDayLabel(highlights.month_day)}`
                    }
                    subtitle="Moments captured around today's date across the years"
                    photos={highlights.on_this_day}
                    showYearBadge
                    onSelectPhoto={setLightboxPhoto}
                />
            )}

            {/* Recently Captured Strip */}
            {highlights && highlights.recent.length > 0 && (
                <PhotoHighlightStrip
                    title="Recently Captured"
                    subtitle="Newest photographs in your archive"
                    photos={highlights.recent}
                    actionLabel="Open Timeline →"
                    onAction={() => nav("timeline")}
                    onSelectPhoto={setLightboxPhoto}
                />
            )}

            {/* Rediscover Random Strip */}
            {highlights && highlights.rediscover.length > 0 && (
                <PhotoHighlightStrip
                    title="Rediscover Memories"
                    subtitle="Random highlights pulled from across your collection"
                    photos={highlights.rediscover}
                    actionLabel={shuffling ? "Shuffling…" : "Shuffle ↻"}
                    onAction={() => void handleShuffle()}
                    onSelectPhoto={setLightboxPhoto}
                />
            )}

            {/* Compact Catalogue Metrics + Latest Scan */}
            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
                    gap: "16px",
                    marginTop: "8px",
                }}
            >
                <section
                    className="bilder-card"
                    style={{
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border)",
                        borderRadius: "12px",
                        padding: "20px 22px",
                    }}
                >
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "12px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "16px" }}>
                            Catalogue Summary
                        </h2>
                        <button
                            type="button"
                            onClick={() => nav("statistics")}
                            style={{
                                border: "none",
                                background: "transparent",
                                color: "#2563eb",
                                fontWeight: 600,
                                fontSize: "12.5px",
                                cursor: "pointer",
                            }}
                        >
                            Full Statistics →
                        </button>
                    </div>
                    <div
                        style={{
                            display: "grid",
                            gridTemplateColumns: "repeat(2, minmax(0, 1fr))",
                            gap: "12px",
                        }}
                    >
                        {isPhase2 ? (
                            <>
                                <MiniStat
                                    label="Logical photos"
                                    value={counts.photos ?? 0}
                                />
                                <MiniStat
                                    label="Physical files"
                                    value={counts.files ?? 0}
                                />
                                <MiniStat
                                    label="File versions"
                                    value={counts.file_versions}
                                />
                                <MiniStat
                                    label="Non-photo findings"
                                    value={counts.findings ?? 0}
                                />
                            </>
                        ) : (
                            <>
                                <MiniStat
                                    label="Sources"
                                    value={counts.sources}
                                />
                                <MiniStat
                                    label="File versions"
                                    value={counts.file_versions}
                                />
                                <MiniStat
                                    label="Source copies"
                                    value={counts.source_copies}
                                />
                                <MiniStat
                                    label="Scans"
                                    value={counts.scan_sessions}
                                />
                            </>
                        )}
                    </div>
                </section>

                <section
                    className="bilder-card"
                    style={{
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border)",
                        borderRadius: "12px",
                        padding: "20px 22px",
                    }}
                >
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "12px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "16px" }}>
                            Latest Scan
                        </h2>
                        <button
                            type="button"
                            onClick={() => nav("scans")}
                            style={{
                                border: "none",
                                background: "transparent",
                                color: "#2563eb",
                                fontWeight: 600,
                                fontSize: "12.5px",
                                cursor: "pointer",
                            }}
                        >
                            Scan History →
                        </button>
                    </div>

                    {latest_scan ? (
                        <dl
                            style={{
                                display: "grid",
                                gridTemplateColumns: "max-content 1fr",
                                gap: "6px 18px",
                                margin: 0,
                                fontSize: "13px",
                            }}
                        >
                            <dt style={{ color: "var(--text-muted)" }}>Run</dt>
                            <dd style={{ margin: 0 }}>
                                #{latest_scan.id} ({latest_scan.status})
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Source</dt>
                            <dd style={{ margin: 0 }}>
                                {latest_scan.source_name}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Completed</dt>
                            <dd style={{ margin: 0 }}>
                                {latest_scan.completed_at
                                    ? latest_scan.completed_at.slice(0, 19).replace("T", " ")
                                    : "In progress"}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Root</dt>
                            <dd
                                style={{
                                    margin: 0,
                                    fontFamily:
                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                    fontSize: "12px",
                                    overflowWrap: "anywhere",
                                }}
                            >
                                {latest_scan.scan_root}
                            </dd>

                            <dt style={{ color: "var(--text-muted)" }}>Scanner</dt>
                            <dd style={{ margin: 0 }}>
                                v{latest_scan.scanner_version}
                            </dd>
                        </dl>
                    ) : (
                        <p style={{ margin: 0, color: "var(--text-muted)", fontSize: "13.5px" }}>
                            No scans have been recorded yet.
                        </p>
                    )}
                </section>
            </div>

            <div
                style={{
                    marginTop: "18px",
                    color: "#94a3b8",
                    fontSize: "12px",
                }}
            >
                Catalogue: <code>{data.database}</code>
            </div>

            {/* Quick Lightbox for Highlight Photos */}
            {lightboxPhoto && (
                <div
                    role="dialog"
                    aria-modal="true"
                    onClick={() => setLightboxPhoto(null)}
                    style={{
                        position: "fixed",
                        inset: 0,
                        background: "rgba(15, 23, 42, 0.86)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        padding: "24px",
                        zIndex: 1000,
                    }}
                >
                    <div
                        onClick={(e) => e.stopPropagation()}
                        style={{
                            maxWidth: "960px",
                            width: "100%",
                            background: "#0f172a",
                            color: "#f8fafc",
                            borderRadius: "14px",
                            overflow: "hidden",
                            border: "1px solid rgba(255,255,255,0.12)",
                            boxShadow: "0 24px 60px rgba(0,0,0,0.5)",
                        }}
                    >
                        <div
                            style={{
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                padding: "12px 16px",
                                borderBottom: "1px solid rgba(255,255,255,0.1)",
                                gap: "12px",
                            }}
                        >
                            <div style={{ minWidth: 0 }}>
                                <div
                                    style={{
                                        fontWeight: 700,
                                        fontSize: "14px",
                                        overflow: "hidden",
                                        textOverflow: "ellipsis",
                                        whiteSpace: "nowrap",
                                    }}
                                >
                                    {lightboxPhoto.title ||
                                        lightboxPhoto.primary_filename ||
                                        `Photo #${lightboxPhoto.id}`}
                                </div>
                                <div
                                    style={{
                                        fontSize: "12px",
                                        color: "#94a3b8",
                                    }}
                                >
                                    {[
                                        lightboxPhoto.captured_at?.slice(0, 10),
                                        lightboxPhoto.camera_model,
                                        lightboxPhoto.width &&
                                        lightboxPhoto.height
                                            ? `${lightboxPhoto.width}×${lightboxPhoto.height}`
                                            : null,
                                    ]
                                        .filter(Boolean)
                                        .join(" · ")}
                                </div>
                            </div>
                            <div style={{ display: "flex", gap: "8px" }}>
                                <a
                                    href={`#/database/photos/${lightboxPhoto.id}`}
                                    onClick={() => setLightboxPhoto(null)}
                                    style={{
                                        padding: "6px 10px",
                                        borderRadius: "6px",
                                        border: "1px solid rgba(255,255,255,0.2)",
                                        color: "#e2e8f0",
                                        textDecoration: "none",
                                        fontSize: "12px",
                                        fontWeight: 600,
                                    }}
                                >
                                    Inspect #{lightboxPhoto.id}
                                </a>
                                <button
                                    type="button"
                                    onClick={() => setLightboxPhoto(null)}
                                    style={{
                                        padding: "6px 10px",
                                        borderRadius: "6px",
                                        border: "none",
                                        background: "rgba(255,255,255,0.16)",
                                        color: "#ffffff",
                                        fontWeight: 600,
                                        fontSize: "12px",
                                        cursor: "pointer",
                                    }}
                                >
                                    Close
                                </button>
                            </div>
                        </div>
                        <div
                            style={{
                                background: "#020617",
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "center",
                                maxHeight: "76vh",
                            }}
                        >
                            <img
                                src={getPhotoPreviewUrl(
                                    lightboxPhoto.id,
                                    "medium",
                                )}
                                alt={
                                    lightboxPhoto.primary_filename ??
                                    `Photo #${lightboxPhoto.id}`
                                }
                                style={{
                                    maxWidth: "100%",
                                    maxHeight: "76vh",
                                    objectFit: "contain",
                                }}
                            />
                        </div>
                    </div>
                </div>
            )}
        </section>
    );
}

function HealthActionCard({
    title,
    metric,
    detail,
    accent,
    onClick,
}: {
    title: string;
    metric: string;
    detail: string;
    accent: string;
    onClick: () => void;
}) {
    return (
        <button
            type="button"
            className="bilder-inspector-tile bilder-card"
            onClick={onClick}
            style={{
                background: "var(--bg-surface)",
                border: "1px solid var(--border)",
                borderLeft: `4px solid ${accent}`,
                borderRadius: "10px",
                padding: "14px 16px",
                textAlign: "left",
                cursor: "pointer",
            }}
        >
            <div
                style={{
                    fontSize: "11.5px",
                    fontWeight: 700,
                    textTransform: "uppercase",
                    letterSpacing: "0.05em",
                    color: "var(--text-muted)",
                }}
            >
                {title}
            </div>
            <div
                style={{
                    fontSize: "20px",
                    fontWeight: 700,
                    color: "var(--text-primary)",
                    marginTop: "4px",
                }}
            >
                {metric}
            </div>
            <div
                style={{
                    fontSize: "12px",
                    color: "var(--text-muted)",
                    marginTop: "4px",
                }}
            >
                {detail}
            </div>
        </button>
    );
}

function PhotoHighlightStrip({
    title,
    subtitle,
    photos,
    showYearBadge = false,
    actionLabel,
    onAction,
    onSelectPhoto,
}: {
    title: string;
    subtitle: string;
    photos: PhotoCardItem[];
    showYearBadge?: boolean;
    actionLabel?: string;
    onAction?: () => void;
    onSelectPhoto: (photo: PhotoCardItem) => void;
}) {
    return (
        <section style={{ marginBottom: "26px" }}>
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-end",
                    gap: "12px",
                    marginBottom: "12px",
                    flexWrap: "wrap",
                }}
            >
                <div>
                    <h2 style={{ margin: 0, fontSize: "18px", fontWeight: 700 }}>
                        {title}
                    </h2>
                    <div
                        style={{
                            fontSize: "12.5px",
                            color: "var(--text-muted)",
                            marginTop: "2px",
                        }}
                    >
                        {subtitle}
                    </div>
                </div>
                {actionLabel && onAction && (
                    <button
                        type="button"
                        onClick={onAction}
                        style={{
                            padding: "6px 12px",
                            borderRadius: "8px",
                            border: "1px solid var(--border-strong)",
                            background: "var(--bg-surface)",
                            color: "var(--link)",
                            fontSize: "12.5px",
                            fontWeight: 600,
                            cursor: "pointer",
                        }}
                    >
                        {actionLabel}
                    </button>
                )}
            </div>

            <div
                style={{
                    display: "grid",
                    gridTemplateColumns:
                        "repeat(auto-fill, minmax(156px, 1fr))",
                    gap: "10px",
                }}
            >
                {photos.map((photo) => {
                    const year = photo.captured_at?.slice(0, 4);
                    return (
                        <button
                            key={photo.id}
                            type="button"
                            onClick={() => onSelectPhoto(photo)}
                            className="bilder-photo-tile"
                            style={{
                                position: "relative",
                                aspectRatio: "4 / 3",
                                borderRadius: "10px",
                                overflow: "hidden",
                                border: "1px solid var(--border)",
                                background: "#0f172a",
                                padding: 0,
                                cursor: "pointer",
                                textAlign: "left",
                            }}
                            title={`${photo.primary_filename ?? `Photo #${photo.id}`}${photo.captured_at ? ` · ${photo.captured_at.slice(0, 10)}` : ""}`}
                        >
                            {photo.previewable ? (
                                <img
                                    src={getPhotoPreviewUrl(photo.id, "thumb")}
                                    alt={
                                        photo.primary_filename ??
                                        `Photo #${photo.id}`
                                    }
                                    loading="lazy"
                                    decoding="async"
                                    style={{
                                        width: "100%",
                                        height: "100%",
                                        objectFit: "cover",
                                        display: "block",
                                    }}
                                />
                            ) : (
                                <div
                                    style={{
                                        width: "100%",
                                        height: "100%",
                                        display: "flex",
                                        alignItems: "center",
                                        justifyContent: "center",
                                        color: "#cbd5e1",
                                        fontSize: "12px",
                                        fontWeight: 600,
                                    }}
                                >
                                    {photo.formats[0]?.toUpperCase() ??
                                        `#${photo.id}`}
                                </div>
                            )}
                            <div
                                style={{
                                    position: "absolute",
                                    inset: "auto 0 0 0",
                                    padding: "16px 8px 6px",
                                    background:
                                        "linear-gradient(transparent, rgba(15,23,42,0.78))",
                                    color: "#f8fafc",
                                    fontSize: "11px",
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "center",
                                    gap: "6px",
                                }}
                            >
                                <span
                                    style={{
                                        overflow: "hidden",
                                        textOverflow: "ellipsis",
                                        whiteSpace: "nowrap",
                                    }}
                                >
                                    {photo.captured_at
                                        ? photo.captured_at.slice(0, 10)
                                        : photo.primary_filename ?? `#${photo.id}`}
                                </span>
                                {showYearBadge && year && (
                                    <span
                                        style={{
                                            padding: "1px 5px",
                                            borderRadius: "4px",
                                            background: "rgba(56,189,248,0.28)",
                                            color: "#e0f2fe",
                                            fontWeight: 700,
                                            flexShrink: 0,
                                        }}
                                    >
                                        {year}
                                    </span>
                                )}
                            </div>
                        </button>
                    );
                })}
            </div>
        </section>
    );
}

function MiniStat({ label, value }: { label: string; value: number }) {
    return (
        <div
            style={{
                padding: "10px 12px",
                borderRadius: "8px",
                background: "var(--bg-subtle)",
                border: "1px solid var(--border-subtle)",
            }}
        >
            <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>{label}</div>
            <div
                style={{
                    fontSize: "20px",
                    fontWeight: 700,
                    marginTop: "2px",
                }}
            >
                {value.toLocaleString()}
            </div>
        </div>
    );
}

export default Overview;
