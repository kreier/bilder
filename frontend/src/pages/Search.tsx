import { useEffect, useState } from "react";

import {
    getSearchFacets,
    searchCatalogue,
    type SearchFacets,
    type SearchResponse,
} from "../api/collections";
import { PhotoGallery } from "../components/PhotoGallery";
import {
    buttonStyle,
    cardStyle,
    EmptyState,
    ErrorBanner,
    inputStyle,
} from "./inspector/shared";

const PAGE_SIZE = 48;

function readInitialSearchParams(): URLSearchParams {
    const hash = window.location.hash;
    const qIdx = hash.indexOf("?");
    return new URLSearchParams(qIdx >= 0 ? hash.slice(qIdx + 1) : "");
}

function Search() {
    const initial = readInitialSearchParams();
    const [q, setQ] = useState(initial.get("q") ?? "");
    const [year, setYear] = useState(initial.get("year") ?? "");
    const [dateFrom, setDateFrom] = useState(initial.get("date_from") ?? "");
    const [dateTo, setDateTo] = useState(initial.get("date_to") ?? "");
    const [camera, setCamera] = useState(initial.get("camera") ?? "");
    const [format, setFormat] = useState(initial.get("format") ?? "");
    const [sourceId, setSourceId] = useState(initial.get("scan_root_id") ?? "");
    const [tag, setTag] = useState(initial.get("tag") ?? "");
    const [person, setPerson] = useState(initial.get("person") ?? "");
    const [collectionId, setCollectionId] = useState(
        initial.get("collection_id") ?? "",
    );
    const [state, setState] = useState(initial.get("state") ?? "");
    const [hasGps, setHasGps] = useState(initial.get("has_gps") === "true");
    const [minRating, setMinRating] = useState(initial.get("min_rating") ?? "");
    const [sort, setSort] = useState(initial.get("sort") ?? "date_desc");
    const [offset, setOffset] = useState(0);
    const [pageInput, setPageInput] = useState("1");
    const [reloadTick, setReloadTick] = useState(0);

    useEffect(() => {
        const onHash = () => {
            const p = readInitialSearchParams();
            if (p.toString()) {
                setQ(p.get("q") ?? "");
                setYear(p.get("year") ?? "");
                setDateFrom(p.get("date_from") ?? "");
                setDateTo(p.get("date_to") ?? "");
                setCamera(p.get("camera") ?? "");
                setFormat(p.get("format") ?? "");
                setSourceId(p.get("scan_root_id") ?? "");
                setTag(p.get("tag") ?? "");
                setPerson(p.get("person") ?? "");
                setCollectionId(p.get("collection_id") ?? "");
                setState(p.get("state") ?? "");
                setHasGps(p.get("has_gps") === "true");
                setMinRating(p.get("min_rating") ?? "");
                setOffset(0);
                setPageInput("1");
            }
        };
        window.addEventListener("hashchange", onHash);
        return () => window.removeEventListener("hashchange", onHash);
    }, []);

    const [facets, setFacets] = useState<SearchFacets | null>(null);
    const [results, setResults] = useState<SearchResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getSearchFacets()
            .then((f) => {
                if (active) setFacets(f);
            })
            .catch(() => {
                // Handled by main search call
            });
        return () => {
            active = false;
        };
    }, [reloadTick]);

    useEffect(() => {
        let active = true;
        searchCatalogue({
            q: q.trim() || undefined,
            year: year || undefined,
            date_from: dateFrom || undefined,
            date_to: dateTo || undefined,
            camera: camera || undefined,
            format: format || undefined,
            scan_root_id: sourceId ? Number(sourceId) : undefined,
            tag: tag || undefined,
            person: person || undefined,
            collection_id: collectionId ? Number(collectionId) : undefined,
            state: state || undefined,
            has_gps: hasGps || undefined,
            min_rating: minRating ? Number(minRating) : undefined,
            sort,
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
                            : "Could not search the catalogue.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [
        q,
        year,
        dateFrom,
        dateTo,
        camera,
        format,
        sourceId,
        tag,
        person,
        collectionId,
        state,
        hasGps,
        minRating,
        sort,
        offset,
        reloadTick,
    ]);

    const resetFilters = () => {
        setQ("");
        setYear("");
        setDateFrom("");
        setDateTo("");
        setCamera("");
        setFormat("");
        setSourceId("");
        setTag("");
        setPerson("");
        setCollectionId("");
        setState("");
        setHasGps(false);
        setMinRating("");
        setOffset(0);
    };

    const hasAnyFilter = Boolean(
        q.trim() ||
            year ||
            dateFrom ||
            dateTo ||
            camera ||
            format ||
            sourceId ||
            tag ||
            person ||
            collectionId ||
            state ||
            hasGps ||
            minRating,
    );

    return (
        <section>
            <div style={{ marginBottom: "22px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    Search
                </h1>
                <p style={{ marginTop: "8px", color: "var(--text-muted)", fontSize: "14.5px" }}>
                    Instant catalogue-backed search across date, location, people,
                    tags, format, camera, source, collections, and state — never
                    rescanning the filesystem.
                </p>
            </div>

            <div
                style={{
                    ...cardStyle,
                    marginBottom: "20px",
                    display: "flex",
                    flexDirection: "column",
                    gap: "12px",
                }}
            >
                <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
                    <input
                        type="search"
                        placeholder="Search title, filename, folder path, camera, lens, tags, or people…"
                        value={q}
                        onChange={(e) => {
                            setQ(e.target.value);
                            setOffset(0);
                        }}
                        style={{ ...inputStyle, flex: "1 1 280px" }}
                    />
                    <select
                        aria-label="Sort results"
                        value={sort}
                        onChange={(e) => {
                            setSort(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="date_desc">Newest captured</option>
                        <option value="date_asc">Oldest captured</option>
                        <option value="rating_desc">Highest rated</option>
                        <option value="id_desc">Newest cataloged</option>
                        <option value="id_asc">Oldest cataloged</option>
                    </select>
                    {hasAnyFilter && (
                        <button type="button" onClick={resetFilters} style={buttonStyle}>
                            Clear filters
                        </button>
                    )}
                </div>

                <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
                    <select
                        aria-label="Filter by year"
                        value={year}
                        onChange={(e) => {
                            setYear(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All years</option>
                        {(facets?.years ?? []).map((y) => (
                            <option key={y.year} value={y.year}>
                                {y.year} ({y.count})
                            </option>
                        ))}
                    </select>

                    <input
                        type="date"
                        aria-label="Captured from date"
                        title="Captured from"
                        value={dateFrom}
                        onChange={(e) => {
                            setDateFrom(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    />
                    <input
                        type="date"
                        aria-label="Captured to date"
                        title="Captured to"
                        value={dateTo}
                        onChange={(e) => {
                            setDateTo(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    />

                    <select
                        aria-label="Filter by camera"
                        value={camera}
                        onChange={(e) => {
                            setCamera(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All cameras</option>
                        {(facets?.cameras ?? []).map((c) => (
                            <option key={c.name} value={c.name}>
                                {c.name} ({c.count})
                            </option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by format"
                        value={format}
                        onChange={(e) => {
                            setFormat(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All formats</option>
                        {(facets?.formats ?? []).map((f) => (
                            <option key={f.format} value={f.format}>
                                .{f.format.toUpperCase()} ({f.count})
                            </option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by source"
                        value={sourceId}
                        onChange={(e) => {
                            setSourceId(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All sources</option>
                        {(facets?.sources ?? []).map((s) => (
                            <option key={s.id} value={String(s.id)}>
                                {s.label} ({s.count})
                            </option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by tag"
                        value={tag}
                        onChange={(e) => {
                            setTag(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All tags</option>
                        {(facets?.tags ?? []).map((t) => (
                            <option key={t.name} value={t.name}>
                                #{t.name} ({t.count})
                            </option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by person"
                        value={person}
                        onChange={(e) => {
                            setPerson(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All people</option>
                        {(facets?.people ?? []).map((p) => (
                            <option key={p.id} value={p.name}>
                                {p.name} ({p.photo_count})
                            </option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by collection"
                        value={collectionId}
                        onChange={(e) => {
                            setCollectionId(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All collections</option>
                        {(facets?.collections ?? []).map((c) => (
                            <option key={c.id} value={String(c.id)}>
                                {c.name} ({c.photo_count})
                            </option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by state"
                        value={state}
                        onChange={(e) => {
                            setState(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">All states</option>
                        <option value="active">active</option>
                        <option value="missing">missing</option>
                        <option value="quarantined">quarantined</option>
                    </select>

                    <select
                        aria-label="Minimum rating"
                        value={minRating}
                        onChange={(e) => {
                            setMinRating(e.target.value);
                            setOffset(0);
                        }}
                        style={inputStyle}
                    >
                        <option value="">Any rating</option>
                        <option value="5">★★★★★ (5)</option>
                        <option value="4">★★★★+ (4+)</option>
                        <option value="3">★★★+ (3+)</option>
                        <option value="1">★+ (1+)</option>
                    </select>

                    <label
                        style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: "5px",
                            fontSize: "13px",
                            color: "var(--text-secondary)",
                            cursor: "pointer",
                        }}
                    >
                        <input
                            type="checkbox"
                            checked={hasGps}
                            onChange={(e) => {
                                setHasGps(e.target.checked);
                                setOffset(0);
                            }}
                        />
                        Has GPS
                    </label>
                </div>
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !results && <p style={{ color: "var(--text-muted)" }}>Searching catalogue…</p>}

            {!error && results && (
                <>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: "14px",
                            fontSize: "13.5px",
                            color: "var(--text-muted)",
                        }}
                    >
                        <span>
                            Showing{" "}
                            <strong>
                                {results.photos.length === 0
                                    ? 0
                                    : offset + 1}
                                –{offset + results.photos.length}
                            </strong>{" "}
                            of <strong>{results.total.toLocaleString()}</strong>{" "}
                            photo(s)
                        </span>
                        {results.total > PAGE_SIZE &&
                            (() => {
                                const totalPages = Math.max(
                                    1,
                                    Math.ceil(results.total / PAGE_SIZE),
                                );
                                const currentPage =
                                    Math.floor(offset / PAGE_SIZE) + 1;
                                const jumpTo = (p: number) => {
                                    const clamped = Math.min(
                                        totalPages,
                                        Math.max(1, p),
                                    );
                                    setOffset((clamped - 1) * PAGE_SIZE);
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
                                                const n = Number(pageInput);
                                                if (Number.isInteger(n)) {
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
                                                    setPageInput(e.target.value)
                                                }
                                                style={{
                                                    ...inputStyle,
                                                    width: "62px",
                                                    padding: "5px 8px",
                                                    fontSize: "13px",
                                                }}
                                            />
                                            <span>
                                                / {totalPages.toLocaleString()}
                                            </span>
                                        </form>
                                        <button
                                            type="button"
                                            disabled={currentPage >= totalPages}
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
                        <EmptyState message="No cataloged photos match your search filters." />
                    ) : (
                        <PhotoGallery
                            photos={results.photos}
                            collections={facets?.collections ?? []}
                            onChanged={() => setReloadTick((t) => t + 1)}
                        />
                    )}
                </>
            )}
        </section>
    );
}

export default Search;
