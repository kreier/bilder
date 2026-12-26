import { useEffect, useMemo, useState } from "react";

import {
    getCollections,
    getTimeline,
    searchCatalogue,
    type CollectionItem,
    type SearchResponse,
    type TimelineResponse,
} from "../api/collections";

type TimelineYearBucket = TimelineResponse["years"][number];
import { PhotoGallery } from "../components/PhotoGallery";
import {
    buttonStyle,
    cardStyle,
    EmptyState,
    ErrorBanner,
    inputStyle,
} from "./inspector/shared";

const MONTH_NAMES: Record<string, string> = {
    "01": "January",
    "02": "February",
    "03": "March",
    "04": "April",
    "05": "May",
    "06": "June",
    "07": "July",
    "08": "August",
    "09": "September",
    "10": "October",
    "11": "November",
    "12": "December",
};

const MONTH_SHORT: Record<string, string> = {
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

const ALL_MONTH_KEYS = [
    "01",
    "02",
    "03",
    "04",
    "05",
    "06",
    "07",
    "08",
    "09",
    "10",
    "11",
    "12",
] as const;

const PAGE_SIZE = 48;

function MonthColumnChart({
    yearBucket,
    selectedMonth,
    onSelectMonth,
}: {
    yearBucket: TimelineYearBucket;
    selectedMonth: string;
    onSelectMonth: (month: string) => void;
}) {
    const countMap = new Map(
        yearBucket.months.map((m) => [m.month, m.count]),
    );
    const maxCount = Math.max(
        1,
        ...yearBucket.months.map((m) => m.count),
    );

    return (
        <div
            style={{
                paddingTop: "10px",
                borderTop: "1px solid var(--border-subtle)",
                display: "flex",
                flexDirection: "column",
                gap: "8px",
            }}
        >
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "8px",
                    flexWrap: "wrap",
                    fontSize: "12px",
                    color: "var(--text-secondary)",
                }}
            >
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                    <strong style={{ color: "var(--text-primary)" }}>
                        {yearBucket.year} by Month
                    </strong>
                    <button
                        type="button"
                        className={
                            !selectedMonth
                                ? "bilder-inspector-tab is-active"
                                : "bilder-inspector-tab"
                        }
                        onClick={() => onSelectMonth("")}
                    >
                        All of {yearBucket.year} (
                        {yearBucket.count.toLocaleString()})
                    </button>
                </div>
                <span style={{ fontSize: "11.5px", color: "#94a3b8" }}>
                    Click a month bar to filter
                </span>
            </div>

            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(12, minmax(0, 1fr))",
                    gap: "6px",
                    alignItems: "end",
                    height: "74px",
                    padding: "4px 2px 0",
                    borderBottom: "1px solid var(--border)",
                }}
            >
                {ALL_MONTH_KEYS.map((mk) => {
                    const count = countMap.get(mk) ?? 0;
                    const isSelected = selectedMonth === mk;
                    const pct = count > 0 ? (count / maxCount) * 100 : 0;
                    return (
                        <button
                            key={mk}
                            type="button"
                            disabled={count === 0}
                            title={`${MONTH_NAMES[mk]} ${yearBucket.year}: ${count.toLocaleString()} photo(s)`}
                            onClick={() => onSelectMonth(isSelected ? "" : mk)}
                            style={{
                                height: "100%",
                                border: "none",
                                padding: 0,
                                background: "transparent",
                                display: "flex",
                                flexDirection: "column",
                                justifyContent: "flex-end",
                                alignItems: "center",
                                cursor: count > 0 ? "pointer" : "default",
                            }}
                        >
                            {count > 0 && (
                                <span
                                    style={{
                                        fontSize: "10px",
                                        color: isSelected
                                            ? "#1d4ed8"
                                            : "#64748b",
                                        fontWeight: isSelected ? 700 : 500,
                                        marginBottom: "2px",
                                    }}
                                >
                                    {count >= 1000
                                        ? `${(count / 1000).toFixed(1)}k`
                                        : count}
                                </span>
                            )}
                            <div
                                style={{
                                    width: "100%",
                                    maxWidth: "42px",
                                    height:
                                        count > 0
                                            ? `${Math.max(8, pct * 0.72)}%`
                                            : "2px",
                                    borderRadius: "4px 4px 0 0",
                                    background:
                                        count === 0
                                            ? "#e2e8f0"
                                            : isSelected
                                              ? "#0f766e"
                                              : "#5eead4",
                                }}
                            />
                        </button>
                    );
                })}
            </div>
            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(12, minmax(0, 1fr))",
                    gap: "6px",
                    textAlign: "center",
                    fontSize: "11px",
                    color: "var(--text-muted)",
                }}
            >
                {ALL_MONTH_KEYS.map((mk) => {
                    const isSelected = selectedMonth === mk;
                    return (
                        <div
                            key={mk}
                            style={{
                                fontWeight: isSelected ? 700 : 500,
                                color: isSelected ? "#0f766e" : "#64748b",
                            }}
                        >
                            {MONTH_SHORT[mk]}
                        </div>
                    );
                })}
            </div>
        </div>
    );
}

function YearColumnChart({
    years,
    selectedYear,
    showUndated,
    onSelectYear,
}: {
    years: TimelineYearBucket[];
    selectedYear: string;
    showUndated: boolean;
    onSelectYear: (year: string) => void;
}) {
    const [hoveredYear, setHoveredYear] = useState<TimelineYearBucket | null>(
        null,
    );
    const [useLogScale, setUseLogScale] = useState(false);

    // Chronological order left -> right (oldest -> newest)
    const chartYears = useMemo(() => [...years].reverse(), [years]);
    const maxCount = useMemo(
        () => Math.max(1, ...chartYears.map((y) => y.count)),
        [chartYears],
    );
    const labelStep =
        chartYears.length <= 18
            ? 1
            : chartYears.length <= 42
              ? 2
              : Math.ceil(chartYears.length / 20);

    const activeInfo =
        hoveredYear ??
        (!showUndated && selectedYear
            ? chartYears.find((y) => y.year === selectedYear) ?? null
            : null);

    const computeBarPercent = (count: number): number => {
        if (count <= 0) return 0;
        if (useLogScale) {
            return (Math.log10(count + 1) / Math.log10(maxCount + 1)) * 100;
        }
        return (count / maxCount) * 100;
    };

    return (
        <div
            style={{
                display: "flex",
                flexDirection: "column",
                gap: "10px",
            }}
        >
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "12px",
                    flexWrap: "wrap",
                    fontSize: "12.5px",
                    color: "var(--text-secondary)",
                }}
            >
                <div>
                    <strong style={{ color: "var(--text-primary)" }}>Photos by Year</strong>
                    {activeInfo ? (
                        <span style={{ marginLeft: "10px", color: "var(--link)", fontWeight: 600 }}>
                            {activeInfo.year}: {activeInfo.count.toLocaleString()}{" "}
                            photo{activeInfo.count === 1 ? "" : "s"}
                        </span>
                    ) : (
                        <span style={{ marginLeft: "10px", color: "var(--text-muted)" }}>
                            Click any column to filter ({chartYears[0]?.year}–
                            {chartYears[chartYears.length - 1]?.year})
                        </span>
                    )}
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                    <span style={{ fontSize: "11.5px", color: "#94a3b8" }}>
                        Peak: {maxCount.toLocaleString()}
                    </span>
                    <div
                        role="group"
                        aria-label="Chart Y-axis scale"
                        style={{
                            display: "inline-flex",
                            border: "1px solid var(--border-strong)",
                            borderRadius: "6px",
                            overflow: "hidden",
                            fontSize: "11.5px",
                        }}
                    >
                        <button
                            type="button"
                            onClick={() => setUseLogScale(false)}
                            style={{
                                border: "none",
                                padding: "3px 8px",
                                cursor: "pointer",
                                fontWeight: !useLogScale ? 700 : 500,
                                background: !useLogScale ? "#2563eb" : "var(--bg-surface)",
                                color: !useLogScale ? "#ffffff" : "#475569",
                            }}
                        >
                            Linear
                        </button>
                        <button
                            type="button"
                            onClick={() => setUseLogScale(true)}
                            style={{
                                border: "none",
                                borderLeft: "1px solid #cbd5e1",
                                padding: "3px 8px",
                                cursor: "pointer",
                                fontWeight: useLogScale ? 700 : 500,
                                background: useLogScale ? "#2563eb" : "var(--bg-surface)",
                                color: useLogScale ? "#ffffff" : "#475569",
                            }}
                        >
                            Log
                        </button>
                    </div>
                </div>
            </div>

            <div
                style={{
                    overflowX: "auto",
                    paddingBottom: "4px",
                }}
            >
                <div
                    style={{
                        display: "flex",
                        alignItems: "flex-end",
                        gap: chartYears.length > 24 ? "3px" : "6px",
                        height: "136px",
                        minWidth:
                            chartYears.length > 20
                                ? `${chartYears.length * 22}px`
                                : "100%",
                        padding: "8px 4px 0",
                        borderBottom: "1px solid var(--border)",
                    }}
                >
                    {chartYears.map((yb) => {
                        const isSelected =
                            !showUndated && selectedYear === yb.year;
                        const isHovered = hoveredYear?.year === yb.year;
                        const pct = computeBarPercent(yb.count);
                        return (
                            <button
                                key={yb.year}
                                type="button"
                                title={`${yb.year}: ${yb.count.toLocaleString()} photo(s)`}
                                aria-label={`Filter year ${yb.year} (${yb.count} photos)`}
                                onClick={() => onSelectYear(yb.year)}
                                onMouseEnter={() => setHoveredYear(yb)}
                                onMouseLeave={() =>
                                    setHoveredYear((prev) =>
                                        prev?.year === yb.year ? null : prev,
                                    )
                                }
                                style={{
                                    flex: 1,
                                    minWidth: "14px",
                                    height: "100%",
                                    border: "none",
                                    padding: "0 1px",
                                    margin: 0,
                                    background: isHovered
                                        ? "#f1f5f9"
                                        : "transparent",
                                    borderRadius: "4px 4px 0 0",
                                    display: "flex",
                                    flexDirection: "column",
                                    justifyContent: "flex-end",
                                    alignItems: "center",
                                    cursor: "pointer",
                                }}
                            >
                                <div
                                    style={{
                                        width: "100%",
                                        maxWidth: "36px",
                                        height: `${Math.max(4, pct)}%`,
                                        minHeight: yb.count > 0 ? "4px" : "0px",
                                        borderRadius: "4px 4px 0 0",
                                        background: isSelected
                                            ? "#2563eb"
                                            : isHovered
                                              ? "#3b82f6"
                                              : "#93c5fd",
                                        transition:
                                            "height 160ms ease, background 120ms ease",
                                    }}
                                />
                            </button>
                        );
                    })}
                </div>

                {/* X-axis year labels (labels every 2nd year when > 18 years) */}
                <div
                    style={{
                        display: "flex",
                        gap: chartYears.length > 24 ? "3px" : "6px",
                        minWidth:
                            chartYears.length > 20
                                ? `${chartYears.length * 22}px`
                                : "100%",
                        padding: "5px 4px 0",
                    }}
                >
                    {chartYears.map((yb, idx) => {
                        const isSelected =
                            !showUndated && selectedYear === yb.year;
                        const showLabel =
                            idx % labelStep === 0 ||
                            idx === chartYears.length - 1;
                        return (
                            <div
                                key={yb.year}
                                style={{
                                    flex: 1,
                                    minWidth: "14px",
                                    textAlign: "center",
                                    fontSize: "10.5px",
                                    fontFamily:
                                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                                    fontWeight: isSelected ? 700 : 500,
                                    color: isSelected ? "var(--link)" : "var(--text-muted)",
                                    whiteSpace: "nowrap",
                                    overflow: "visible",
                                }}
                            >
                                {showLabel ? yb.year : ""}
                            </div>
                        );
                    })}
                </div>
            </div>
        </div>
    );
}

function Timeline() {
    const [timeline, setTimeline] = useState<TimelineResponse | null>(null);
    const [collections, setCollections] = useState<CollectionItem[]>([]);
    const [selectedYear, setSelectedYear] = useState<string>("");
    const [selectedMonth, setSelectedMonth] = useState<string>("");
    const [showUndated, setShowUndated] = useState(false);
    const [offset, setOffset] = useState(0);
    const [pageInput, setPageInput] = useState("1");
    const [reloadTick, setReloadTick] = useState(0);
    const [results, setResults] = useState<SearchResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        Promise.all([getTimeline(), getCollections()])
            .then(([tl, cols]) => {
                if (!active) return;
                setError(null);
                setTimeline(tl);
                setCollections(cols.collections);
                if (!selectedYear && !showUndated && tl.years.length > 0) {
                    setSelectedYear(tl.years[0].year);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load timeline.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [reloadTick, selectedYear, showUndated]);

    useEffect(() => {
        if (!timeline) {
            return;
        }
        let active = true;
        searchCatalogue({
            year: !showUndated && selectedYear ? selectedYear : undefined,
            month: !showUndated && selectedMonth ? selectedMonth : undefined,
            undated: showUndated || undefined,
            sort: "date_desc",
            limit: PAGE_SIZE,
            offset,
        })
            .then((res) => {
                if (active) {
                    setError(null);
                    setResults(res);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load timeline photos.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [timeline, selectedYear, selectedMonth, showUndated, offset, reloadTick]);

    const activeYearBucket = timeline?.years.find((y) => y.year === selectedYear);

    const handleSelectYear = (year: string) => {
        setSelectedYear(year);
        setSelectedMonth("");
        setShowUndated(false);
        setOffset(0);
        setPageInput("1");
    };

    return (
        <section>
            <div style={{ marginBottom: "22px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    Timeline
                </h1>
                <p style={{ marginTop: "8px", color: "var(--text-muted)", fontSize: "14.5px" }}>
                    Chronological browsing powered by reconciled EXIF, XMP,
                    manual, and filesystem capture dates.
                </p>
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !timeline && <p style={{ color: "var(--text-muted)" }}>Loading timeline…</p>}

            {!error && timeline && timeline.total_photos === 0 && (
                <EmptyState message="No photos in the catalogue yet. Scan a folder under Browse to populate your timeline." />
            )}

            {!error && timeline && timeline.total_photos > 0 && (
                <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
                    <div
                        style={{
                            ...cardStyle,
                            padding: "16px 18px",
                            display: "flex",
                            flexDirection: "column",
                            gap: "14px",
                        }}
                    >
                        {timeline.years.length > 0 && (
                            <YearColumnChart
                                years={timeline.years}
                                selectedYear={selectedYear}
                                showUndated={showUndated}
                                onSelectYear={handleSelectYear}
                            />
                        )}

                        <div
                            style={{
                                display: "flex",
                                gap: "8px",
                                flexWrap: "wrap",
                                alignItems: "center",
                                paddingTop:
                                    timeline.years.length > 0 ? "10px" : "0",
                                borderTop:
                                    timeline.years.length > 0
                                        ? "1px solid #f1f5f9"
                                        : "none",
                            }}
                        >
                            <span
                                style={{
                                    fontSize: "12px",
                                    fontWeight: 700,
                                    color: "var(--text-muted)",
                                    textTransform: "uppercase",
                                    marginRight: "4px",
                                }}
                            >
                                Filter
                            </span>
                            <button
                                type="button"
                                className={
                                    !selectedYear && !showUndated
                                        ? "bilder-inspector-tab is-active"
                                        : "bilder-inspector-tab"
                                }
                                onClick={() => {
                                    setSelectedYear("");
                                    setSelectedMonth("");
                                    setShowUndated(false);
                                    setOffset(0);
                                }}
                            >
                                All ({timeline.total_photos.toLocaleString()})
                            </button>

                            {timeline.years.length > 0 && (
                                <select
                                    aria-label="Jump to year"
                                    value={showUndated ? "" : selectedYear}
                                    onChange={(e) => {
                                        if (!e.target.value) {
                                            setSelectedYear("");
                                            setSelectedMonth("");
                                            setShowUndated(false);
                                            setOffset(0);
                                        } else {
                                            handleSelectYear(e.target.value);
                                        }
                                    }}
                                    style={{
                                        ...inputStyle,
                                        padding: "5px 10px",
                                        fontSize: "13px",
                                    }}
                                >
                                    <option value="">All years…</option>
                                    {timeline.years.map((yb) => (
                                        <option key={yb.year} value={yb.year}>
                                            {yb.year} ({yb.count.toLocaleString()})
                                        </option>
                                    ))}
                                </select>
                            )}

                            {timeline.undated_count > 0 && (
                                <button
                                    type="button"
                                    className={
                                        showUndated
                                            ? "bilder-inspector-tab is-active"
                                            : "bilder-inspector-tab"
                                    }
                                    onClick={() => {
                                        setShowUndated(true);
                                        setSelectedYear("");
                                        setSelectedMonth("");
                                        setOffset(0);
                                    }}
                                >
                                    Undated ({timeline.undated_count.toLocaleString()})
                                </button>
                            )}
                        </div>

                        {activeYearBucket && !showUndated && (
                            <MonthColumnChart
                                yearBucket={activeYearBucket}
                                selectedMonth={selectedMonth}
                                onSelectMonth={(m) => {
                                    setSelectedMonth(m);
                                    setOffset(0);
                                    setPageInput("1");
                                }}
                            />
                        )}
                    </div>

                    {results && (
                        <>
                            <div
                                style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "center",
                                    fontSize: "13.5px",
                                    color: "var(--text-muted)",
                                }}
                            >
                                <span>
                                    {showUndated
                                        ? "Undated photos"
                                        : selectedYear
                                          ? selectedMonth
                                              ? `${MONTH_NAMES[selectedMonth] ?? selectedMonth} ${selectedYear}`
                                              : selectedYear
                                          : "All photos"}{" "}
                                    — <strong>{results.total.toLocaleString()}</strong>{" "}
                                    photo(s)
                                </span>
                                {results.total > PAGE_SIZE &&
                                    (() => {
                                        const totalPages = Math.max(
                                            1,
                                            Math.ceil(
                                                results.total / PAGE_SIZE,
                                            ),
                                        );
                                        const currentPage =
                                            Math.floor(offset / PAGE_SIZE) + 1;
                                        const jumpTo = (p: number) => {
                                            const clamped = Math.min(
                                                totalPages,
                                                Math.max(1, p),
                                            );
                                            setOffset(
                                                (clamped - 1) * PAGE_SIZE,
                                            );
                                            setPageInput(String(clamped));
                                        };
                                        return (
                                            <div
                                                style={{
                                                    display: "flex",
                                                    gap: "8px",
                                                    alignItems: "center",
                                                    flexWrap: "wrap",
                                                }}
                                            >
                                                <button
                                                    type="button"
                                                    disabled={offset === 0}
                                                    onClick={() =>
                                                        jumpTo(currentPage - 1)
                                                    }
                                                    style={buttonStyle}
                                                >
                                                    ← Previous
                                                </button>
                                                <form
                                                    onSubmit={(e) => {
                                                        e.preventDefault();
                                                        const n =
                                                            Number(pageInput);
                                                        if (
                                                            Number.isInteger(n)
                                                        ) {
                                                            jumpTo(n);
                                                        }
                                                    }}
                                                    style={{
                                                        display: "inline-flex",
                                                        alignItems: "center",
                                                        gap: "5px",
                                                        fontSize: "13px",
                                                    }}
                                                >
                                                    <span>Page</span>
                                                    <input
                                                        type="number"
                                                        min={1}
                                                        max={totalPages}
                                                        value={pageInput}
                                                        onChange={(e) =>
                                                            setPageInput(
                                                                e.target.value,
                                                            )
                                                        }
                                                        style={{
                                                            ...inputStyle,
                                                            width: "62px",
                                                            padding: "5px 8px",
                                                            fontSize: "13px",
                                                        }}
                                                    />
                                                    <span>
                                                        /{" "}
                                                        {totalPages.toLocaleString()}
                                                    </span>
                                                </form>
                                                <button
                                                    type="button"
                                                    disabled={
                                                        currentPage >=
                                                        totalPages
                                                    }
                                                    onClick={() =>
                                                        jumpTo(currentPage + 1)
                                                    }
                                                    style={buttonStyle}
                                                >
                                                    Next →
                                                </button>
                                            </div>
                                        );
                                    })()}
                            </div>

                            {results.photos.length === 0 ? (
                                <EmptyState message="No photos in this date range." />
                            ) : (
                                <PhotoGallery
                                    photos={results.photos}
                                    collections={collections}
                                    onChanged={() => setReloadTick((t) => t + 1)}
                                />
                            )}
                        </>
                    )}
                </div>
            )}
        </section>
    );
}

export default Timeline;
