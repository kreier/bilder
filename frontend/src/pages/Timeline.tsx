import { useEffect, useState } from "react";

import {
    getCollections,
    getTimeline,
    searchCatalogue,
    type CollectionItem,
    type SearchResponse,
    type TimelineResponse,
} from "../api/collections";
import { PhotoGallery } from "../components/PhotoGallery";
import {
    buttonStyle,
    cardStyle,
    EmptyState,
    ErrorBanner,
    StatusBadge,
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

const PAGE_SIZE = 48;

function Timeline() {
    const [timeline, setTimeline] = useState<TimelineResponse | null>(null);
    const [collections, setCollections] = useState<CollectionItem[]>([]);
    const [selectedYear, setSelectedYear] = useState<string>("");
    const [selectedMonth, setSelectedMonth] = useState<string>("");
    const [showUndated, setShowUndated] = useState(false);
    const [offset, setOffset] = useState(0);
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

    return (
        <section>
            <div style={{ marginBottom: "22px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                    <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                        Timeline
                    </h1>
                    <StatusBadge value="classified" label="Stage 5" />
                </div>
                <p style={{ marginTop: "8px", color: "#64748b", fontSize: "14.5px" }}>
                    Chronological browsing powered by reconciled EXIF, XMP,
                    manual, and filesystem capture dates.
                </p>
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !timeline && <p style={{ color: "#64748b" }}>Loading timeline…</p>}

            {!error && timeline && timeline.total_photos === 0 && (
                <EmptyState message="No photos in the catalogue yet. Scan a folder under Browse to populate your timeline." />
            )}

            {!error && timeline && timeline.total_photos > 0 && (
                <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
                    <div
                        style={{
                            ...cardStyle,
                            padding: "14px 16px",
                            display: "flex",
                            flexDirection: "column",
                            gap: "12px",
                        }}
                    >
                        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
                            <span style={{ fontSize: "12px", fontWeight: 700, color: "#64748b", textTransform: "uppercase", marginRight: "4px" }}>
                                Year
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
                            {timeline.years.map((yb) => (
                                <button
                                    key={yb.year}
                                    type="button"
                                    className={
                                        !showUndated && selectedYear === yb.year
                                            ? "bilder-inspector-tab is-active"
                                            : "bilder-inspector-tab"
                                    }
                                    onClick={() => {
                                        setSelectedYear(yb.year);
                                        setSelectedMonth("");
                                        setShowUndated(false);
                                        setOffset(0);
                                    }}
                                >
                                    {yb.year} ({yb.count.toLocaleString()})
                                </button>
                            ))}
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
                            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center", paddingTop: "8px", borderTop: "1px solid #f1f5f9" }}>
                                <span style={{ fontSize: "12px", fontWeight: 700, color: "#64748b", textTransform: "uppercase", marginRight: "4px" }}>
                                    Month
                                </span>
                                <button
                                    type="button"
                                    className={
                                        !selectedMonth
                                            ? "bilder-inspector-tab is-active"
                                            : "bilder-inspector-tab"
                                    }
                                    onClick={() => {
                                        setSelectedMonth("");
                                        setOffset(0);
                                    }}
                                >
                                    All of {activeYearBucket.year}
                                </button>
                                {activeYearBucket.months.map((m) => (
                                    <button
                                        key={m.month}
                                        type="button"
                                        className={
                                            selectedMonth === m.month
                                                ? "bilder-inspector-tab is-active"
                                                : "bilder-inspector-tab"
                                        }
                                        onClick={() => {
                                            setSelectedMonth(m.month);
                                            setOffset(0);
                                        }}
                                    >
                                        {MONTH_NAMES[m.month] ?? m.month} ({m.count})
                                    </button>
                                ))}
                            </div>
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
                                    color: "#64748b",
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
                                {results.total > PAGE_SIZE && (
                                    <div style={{ display: "flex", gap: "8px" }}>
                                        <button
                                            type="button"
                                            disabled={offset === 0}
                                            onClick={() =>
                                                setOffset((o) =>
                                                    Math.max(0, o - PAGE_SIZE),
                                                )
                                            }
                                            style={buttonStyle}
                                        >
                                            ← Previous
                                        </button>
                                        <button
                                            type="button"
                                            disabled={offset + PAGE_SIZE >= results.total}
                                            onClick={() =>
                                                setOffset((o) => o + PAGE_SIZE)
                                            }
                                            style={buttonStyle}
                                        >
                                            Next →
                                        </button>
                                    </div>
                                )}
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
