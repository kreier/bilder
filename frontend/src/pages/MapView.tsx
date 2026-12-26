import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
    getCollections,
    getMapClusters,
    getMapPhotos,
    type CollectionItem,
    type MapClusterItem,
    type MapClustersResponse,
    type MapZoomBucket,
    type SearchResponse,
} from "../api/collections";
import { PhotoGallery } from "../components/PhotoGallery";
import { WORLD_COUNTRIES_110M, WORLD_NORM_SIZE } from "../utils/worldMap";
import {
    buttonStyle,
    cardStyle,
    EmptyState,
    ErrorBanner,
    monoStyle,
} from "./inspector/shared";

const PAGE_SIZE = 48;
const TILE_SIZE = 256;
const MIN_ZOOM = 2;
const MAX_ZOOM = 16;
const MAP_HEIGHT = 480;

type MapLayerMode = "osm" | "offline";

// Web Mercator projection helpers
function clampLat(lat: number): number {
    return Math.max(-82, Math.min(82, lat));
}

function normalizeLon(lon: number): number {
    let wrapped = ((lon + 180) % 360 + 360) % 360 - 180;
    if (wrapped === -180 && lon > 0) wrapped = 180;
    return wrapped;
}

function lonToWorldX(lon: number, zoom: number): number {
    return ((lon + 180) / 360) * TILE_SIZE * 2 ** zoom;
}

function latToWorldY(lat: number, zoom: number): number {
    const rad = (clampLat(lat) * Math.PI) / 180;
    const merc = Math.log(Math.tan(rad) + 1 / Math.cos(rad));
    return ((1 - merc / Math.PI) / 2) * TILE_SIZE * 2 ** zoom;
}

function worldXToLon(wx: number, zoom: number): number {
    const worldSize = TILE_SIZE * 2 ** zoom;
    return normalizeLon((wx / worldSize) * 360 - 180);
}

function worldYToLat(wy: number, zoom: number): number {
    const worldSize = TILE_SIZE * 2 ** zoom;
    const n = Math.PI - (2 * Math.PI * wy) / worldSize;
    return clampLat((180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n))));
}

function zoomLevelToBucket(z: number): MapZoomBucket {
    if (z <= 4) return "world";
    if (z <= 7) return "region";
    if (z <= 11) return "local";
    return "street";
}

function computeFitView(
    clusters: MapClusterItem[],
    viewportWidth: number,
    viewportHeight: number,
): { lat: number; lon: number; zoom: number } {
    if (clusters.length === 0) {
        return { lat: 25, lon: 15, zoom: 2 };
    }
    let minLat = 90;
    let maxLat = -90;
    let minLon = 180;
    let maxLon = -180;
    for (const c of clusters) {
        minLat = Math.min(minLat, c.bounds.lat_min);
        maxLat = Math.max(maxLat, c.bounds.lat_max);
        minLon = Math.min(minLon, c.bounds.lon_min);
        maxLon = Math.max(maxLon, c.bounds.lon_max);
    }
    const centerLat = clampLat((minLat + maxLat) / 2);
    const centerLon = (minLon + maxLon) / 2;

    if (clusters.length === 1 && maxLat - minLat < 0.05 && maxLon - minLon < 0.05) {
        return { lat: centerLat, lon: centerLon, zoom: 11 };
    }

    for (let z = 13; z >= MIN_ZOOM; z--) {
        const dx = Math.abs(lonToWorldX(maxLon, z) - lonToWorldX(minLon, z));
        const dy = Math.abs(latToWorldY(minLat, z) - latToWorldY(maxLat, z));
        if (dx <= viewportWidth * 0.72 && dy <= viewportHeight * 0.72) {
            return { lat: centerLat, lon: centerLon, zoom: z };
        }
    }
    return { lat: centerLat, lon: centerLon, zoom: MIN_ZOOM };
}

function MapView() {
    const [layerMode, setLayerMode] = useState<MapLayerMode>("osm");
    const [mapZoom, setMapZoom] = useState<number>(3);
    const [centerLat, setCenterLat] = useState<number>(25);
    const [centerLon, setCenterLon] = useState<number>(15);
    const [viewportWidth, setViewportWidth] = useState<number>(960);
    const [isDragging, setIsDragging] = useState(false);

    const [data, setData] = useState<MapClustersResponse | null>(null);
    const [collections, setCollections] = useState<CollectionItem[]>([]);
    const [selectedCluster, setSelectedCluster] =
        useState<MapClusterItem | null>(null);
    const [hoveredCluster, setHoveredCluster] =
        useState<MapClusterItem | null>(null);
    const [hoveredCountry, setHoveredCountry] = useState<string | null>(null);
    const [photosResult, setPhotosResult] = useState<SearchResponse | null>(
        null,
    );
    const [offset, setOffset] = useState(0);
    const [reloadTick, setReloadTick] = useState(0);
    const [error, setError] = useState<string | null>(null);

    const mapContainerRef = useRef<HTMLDivElement | null>(null);
    const hasAutoFittedRef = useRef(false);
    const lastWheelZoomTsRef = useRef(0);
    const dragRef = useRef<{
        active: boolean;
        moved: boolean;
        startX: number;
        startY: number;
        startWorldX: number;
        startWorldY: number;
        zoom: number;
    } | null>(null);

    const bucket: MapZoomBucket = zoomLevelToBucket(mapZoom);

    // Track responsive map viewport width
    useEffect(() => {
        const el = mapContainerRef.current;
        if (!el) return;
        const updateWidth = () => {
            const w = el.clientWidth;
            if (w > 0) setViewportWidth(w);
        };
        updateWidth();
        if (typeof ResizeObserver !== "undefined") {
            const ro = new ResizeObserver(updateWidth);
            ro.observe(el);
            return () => ro.disconnect();
        }
        window.addEventListener("resize", updateWidth);
        return () => window.removeEventListener("resize", updateWidth);
    }, [data?.total_gps_photos]);

    // Load spatial clusters whenever zoom bucket changes
    useEffect(() => {
        let active = true;
        Promise.all([getMapClusters(bucket), getCollections()])
            .then(([clusterResp, colsResp]) => {
                if (!active) return;
                setError(null);
                setData(clusterResp);
                setCollections(colsResp.collections);

                if (!hasAutoFittedRef.current && clusterResp.clusters.length > 0) {
                    hasAutoFittedRef.current = true;
                    const fitted = computeFitView(
                        clusterResp.clusters,
                        viewportWidth,
                        MAP_HEIGHT,
                    );
                    setCenterLat(fitted.lat);
                    setCenterLon(fitted.lon);
                    setMapZoom(fitted.zoom);
                }

                setSelectedCluster((prev) => {
                    if (
                        prev &&
                        clusterResp.clusters.some((c) => c.id === prev.id)
                    ) {
                        return (
                            clusterResp.clusters.find(
                                (c) => c.id === prev.id,
                            ) ?? null
                        );
                    }
                    return prev ?? clusterResp.clusters[0] ?? null;
                });
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load GPS map clusters.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [bucket, reloadTick, viewportWidth]);

    // Load photos inside selected cluster bounds
    useEffect(() => {
        if (!selectedCluster) {
            return;
        }
        let active = true;
        getMapPhotos(selectedCluster.bounds, PAGE_SIZE, offset)
            .then((res) => {
                if (active) {
                    setError(null);
                    setPhotosResult(res);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load photos for selected location.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [selectedCluster, offset, reloadTick]);

    const zoomAtPoint = useCallback(
        (nextZoomRaw: number, clientX?: number, clientY?: number) => {
            const nextZoom = Math.max(
                MIN_ZOOM,
                Math.min(MAX_ZOOM, Math.round(nextZoomRaw)),
            );
            if (nextZoom === mapZoom) return;

            const el = mapContainerRef.current;
            if (el && clientX !== undefined && clientY !== undefined) {
                const rect = el.getBoundingClientRect();
                const offsetX = clientX - rect.left - rect.width / 2;
                const offsetY = clientY - rect.top - rect.height / 2;
                const cursorWorldX = lonToWorldX(centerLon, mapZoom) + offsetX;
                const cursorWorldY = latToWorldY(centerLat, mapZoom) + offsetY;
                const cursorLon = worldXToLon(cursorWorldX, mapZoom);
                const cursorLat = worldYToLat(cursorWorldY, mapZoom);

                const nextCenterWorldX =
                    lonToWorldX(cursorLon, nextZoom) - offsetX;
                const nextCenterWorldY =
                    latToWorldY(cursorLat, nextZoom) - offsetY;
                setCenterLon(worldXToLon(nextCenterWorldX, nextZoom));
                setCenterLat(worldYToLat(nextCenterWorldY, nextZoom));
            }
            setMapZoom(nextZoom);
        },
        [mapZoom, centerLat, centerLon],
    );

    const handleFitAll = () => {
        if (!data || data.clusters.length === 0) return;
        const fitted = computeFitView(data.clusters, viewportWidth, MAP_HEIGHT);
        setCenterLat(fitted.lat);
        setCenterLon(fitted.lon);
        setMapZoom(fitted.zoom);
    };

    const handleZoomToCluster = (cl: MapClusterItem) => {
        setSelectedCluster(cl);
        setOffset(0);
        setCenterLat(cl.lat);
        setCenterLon(cl.lon);
        setMapZoom((z) => Math.min(MAX_ZOOM, Math.max(z + 3, 10)));
    };

    // Attach a non-passive wheel listener directly to the map viewport so
    // mousewheel scrolling zooms the map cleanly without scrolling the page.
    useEffect(() => {
        const el = mapContainerRef.current;
        if (!el) return;
        const onNativeWheel = (e: WheelEvent) => {
            e.preventDefault();
            e.stopPropagation();
            if (e.deltaY === 0) return;
            const now = performance.now();
            if (now - lastWheelZoomTsRef.current < 110) {
                return;
            }
            lastWheelZoomTsRef.current = now;
            const delta = e.deltaY < 0 ? 1 : -1;
            zoomAtPoint(mapZoom + delta, e.clientX, e.clientY);
        };
        el.addEventListener("wheel", onNativeWheel, { passive: false });
        return () => el.removeEventListener("wheel", onNativeWheel);
    }, [mapZoom, zoomAtPoint, data?.total_gps_photos]);

    // Compute visible Web Mercator tiles for current viewport
    const centerWX = lonToWorldX(centerLon, mapZoom);
    const centerWY = latToWorldY(centerLat, mapZoom);
    const worldPixels = TILE_SIZE * 2 ** mapZoom;

    const visibleTiles = useMemo(() => {
        if (layerMode !== "osm") return [];
        const n = 2 ** mapZoom;
        const minWX = centerWX - viewportWidth / 2;
        const maxWX = centerWX + viewportWidth / 2;
        const minWY = centerWY - MAP_HEIGHT / 2;
        const maxWY = centerWY + MAP_HEIGHT / 2;

        const minTX = Math.floor(minWX / TILE_SIZE);
        const maxTX = Math.floor(maxWX / TILE_SIZE);
        const minTY = Math.max(0, Math.floor(minWY / TILE_SIZE));
        const maxTY = Math.min(n - 1, Math.floor(maxWY / TILE_SIZE));

        const tiles: Array<{
            key: string;
            url: string;
            left: number;
            top: number;
        }> = [];
        for (let ty = minTY; ty <= maxTY; ty++) {
            for (let tx = minTX; tx <= maxTX; tx++) {
                const wrappedX = ((tx % n) + n) % n;
                tiles.push({
                    key: `${mapZoom}-${tx}-${ty}`,
                    url: `https://tile.openstreetmap.org/${mapZoom}/${wrappedX}/${ty}.png`,
                    left: Math.round(tx * TILE_SIZE - minWX),
                    top: Math.round(ty * TILE_SIZE - minWY),
                });
            }
        }
        return tiles;
    }, [layerMode, mapZoom, centerWX, centerWY, viewportWidth]);

    // Project clusters to current viewport pixel positions
    const projectedClusters = useMemo(() => {
        if (!data) return [];
        const halfW = viewportWidth / 2;
        const halfH = MAP_HEIGHT / 2;
        return data.clusters
            .map((cl) => {
                let dx = lonToWorldX(cl.lon, mapZoom) - centerWX;
                // Shortest horizontal wrap around world
                if (dx > worldPixels / 2) dx -= worldPixels;
                if (dx < -worldPixels / 2) dx += worldPixels;
                const dy = latToWorldY(cl.lat, mapZoom) - centerWY;
                const x = halfW + dx;
                const y = halfH + dy;
                return { cluster: cl, x, y };
            })
            .filter(
                (item) =>
                    item.x >= -36 &&
                    item.x <= viewportWidth + 36 &&
                    item.y >= -36 &&
                    item.y <= MAP_HEIGHT + 36,
            );
    }, [data, mapZoom, centerWX, centerWY, viewportWidth, worldPixels]);

    const activeInfo = hoveredCluster ?? selectedCluster;

    return (
        <section>
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "16px",
                    flexWrap: "wrap",
                    marginBottom: "18px",
                }}
            >
                <div>
                    <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                        Locations &amp; GPS Map
                    </h1>
                    <p
                        style={{
                            marginTop: "8px",
                            color: "var(--text-muted)",
                            fontSize: "14.5px",
                        }}
                    >
                        Drag to pan, scroll or double-click to zoom from world
                        view down to street level. Click any cluster to browse
                        its photos below.
                    </p>
                </div>

                <div
                    style={{
                        display: "flex",
                        gap: "8px",
                        alignItems: "center",
                        flexWrap: "wrap",
                    }}
                >
                    <div
                        role="group"
                        aria-label="Map layer style"
                        style={{
                            display: "inline-flex",
                            border: "1px solid var(--border-strong)",
                            borderRadius: "8px",
                            overflow: "hidden",
                            background: "var(--bg-surface)",
                        }}
                    >
                        <button
                            type="button"
                            onClick={() => setLayerMode("osm")}
                            style={{
                                border: "none",
                                borderRight: "1px solid var(--border-strong)",
                                padding: "7px 12px",
                                fontSize: "12.5px",
                                fontWeight: layerMode === "osm" ? 700 : 500,
                                background:
                                    layerMode === "osm" ? "#2563eb" : "var(--bg-surface)",
                                color:
                                    layerMode === "osm" ? "#ffffff" : "var(--text-secondary)",
                                cursor: "pointer",
                            }}
                        >
                            Tiled Map (OSM)
                        </button>
                        <button
                            type="button"
                            onClick={() => setLayerMode("offline")}
                            style={{
                                border: "none",
                                padding: "7px 12px",
                                fontSize: "12.5px",
                                fontWeight: layerMode === "offline" ? 700 : 500,
                                background:
                                    layerMode === "offline"
                                        ? "#2563eb"
                                        : "var(--bg-surface)",
                                color:
                                    layerMode === "offline"
                                        ? "#ffffff"
                                        : "var(--text-secondary)",
                                cursor: "pointer",
                            }}
                        >
                            Offline Vector
                        </button>
                    </div>
                </div>
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && (
                <p style={{ color: "var(--text-muted)" }}>Loading GPS clusters…</p>
            )}

            {!error && data && data.total_gps_photos === 0 && (
                <EmptyState message="No geotagged photos in the catalogue yet. Photos with EXIF/XMP GPS coordinates will appear here automatically." />
            )}

            {!error && data && data.total_gps_photos > 0 && (
                <div
                    style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: "18px",
                    }}
                >
                    <div style={{ ...cardStyle, padding: "14px 16px" }}>
                        <div
                            style={{
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                flexWrap: "wrap",
                                gap: "10px",
                                marginBottom: "10px",
                                fontSize: "13px",
                                color: "var(--text-secondary)",
                            }}
                        >
                            <div>
                                <strong>
                                    {data.total_gps_photos.toLocaleString()}
                                </strong>{" "}
                                geotagged photo(s) ·{" "}
                                <strong>
                                    {data.cluster_count.toLocaleString()}
                                </strong>{" "}
                                cluster(s) at{" "}
                                <strong style={{ textTransform: "capitalize" }}>
                                    {bucket}
                                </strong>{" "}
                                detail (z={mapZoom})
                            </div>

                            {activeInfo && (
                                <div
                                    style={{
                                        display: "flex",
                                        alignItems: "center",
                                        gap: "10px",
                                        flexWrap: "wrap",
                                    }}
                                >
                                    <span
                                        style={{
                                            ...monoStyle,
                                            color: "var(--link)",
                                            fontWeight: 600,
                                        }}
                                    >
                                        {activeInfo.lat.toFixed(4)},{" "}
                                        {activeInfo.lon.toFixed(4)} (
                                        {activeInfo.count.toLocaleString()}{" "}
                                        photo
                                        {activeInfo.count === 1 ? "" : "s"})
                                    </span>
                                    <a
                                        href={`https://www.openstreetmap.org/?mlat=${activeInfo.lat}&mlon=${activeInfo.lon}#map=${Math.max(mapZoom, 12)}/${activeInfo.lat}/${activeInfo.lon}`}
                                        target="_blank"
                                        rel="noreferrer"
                                        style={{
                                            color: "#2563eb",
                                            fontWeight: 600,
                                            textDecoration: "none",
                                        }}
                                    >
                                        OpenStreetMap ↗
                                    </a>
                                </div>
                            )}
                        </div>

                        {/* Interactive Slippy Tile Map Viewport */}
                        <div
                            ref={mapContainerRef}
                            onDoubleClick={(e) => {
                                zoomAtPoint(mapZoom + 2, e.clientX, e.clientY);
                            }}
                            onPointerDown={(e) => {
                                if ((e.target as HTMLElement).closest("button")) {
                                    return;
                                }
                                e.currentTarget.setPointerCapture(e.pointerId);
                                dragRef.current = {
                                    active: true,
                                    moved: false,
                                    startX: e.clientX,
                                    startY: e.clientY,
                                    startWorldX: centerWX,
                                    startWorldY: centerWY,
                                    zoom: mapZoom,
                                };
                                setIsDragging(true);
                            }}
                            onPointerMove={(e) => {
                                const drag = dragRef.current;
                                if (!drag || !drag.active) return;
                                const dx = e.clientX - drag.startX;
                                const dy = e.clientY - drag.startY;
                                if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
                                    drag.moved = true;
                                }
                                const nextWX = drag.startWorldX - dx;
                                const nextWY = Math.max(
                                    0,
                                    Math.min(
                                        TILE_SIZE * 2 ** drag.zoom,
                                        drag.startWorldY - dy,
                                    ),
                                );
                                setCenterLon(worldXToLon(nextWX, drag.zoom));
                                setCenterLat(worldYToLat(nextWY, drag.zoom));
                            }}
                            onPointerUp={() => {
                                if (dragRef.current) {
                                    dragRef.current.active = false;
                                }
                                setIsDragging(false);
                            }}
                            onPointerCancel={() => {
                                if (dragRef.current) {
                                    dragRef.current.active = false;
                                }
                                setIsDragging(false);
                            }}
                            style={{
                                position: "relative",
                                width: "100%",
                                height: `${MAP_HEIGHT}px`,
                                borderRadius: "10px",
                                overflow: "hidden",
                                border: "1px solid var(--border-strong)",
                                background:
                                    layerMode === "osm"
                                        ? "var(--map-osm-bg)"
                                        : "var(--map-ocean)",
                                cursor: isDragging ? "grabbing" : "grab",
                                userSelect: "none",
                                touchAction: "none",
                            }}
                        >
                            {/* Tiled OSM Layer */}
                            {layerMode === "osm" &&
                                visibleTiles.map((tile) => (
                                    <img
                                        key={tile.key}
                                        className="bilder-osm-tile"
                                        src={tile.url}
                                        alt=""
                                        draggable={false}
                                        decoding="async"
                                        style={{
                                            position: "absolute",
                                            left: `${tile.left}px`,
                                            top: `${tile.top}px`,
                                            width: `${TILE_SIZE}px`,
                                            height: `${TILE_SIZE}px`,
                                            pointerEvents: "none",
                                            userSelect: "none",
                                        }}
                                    />
                                ))}

                            {/* Offline Natural Earth 110m Vector World + Coordinate Graticule Layer */}
                            {layerMode === "offline" && (
                                <svg
                                    width={viewportWidth}
                                    height={MAP_HEIGHT}
                                    onMouseLeave={() => setHoveredCountry(null)}
                                    style={{
                                        position: "absolute",
                                        inset: 0,
                                    }}
                                >
                                    {/* Coordinate graticule behind landmasses */}
                                    {[-60, -30, 0, 30, 60].map((lat) => {
                                        const y =
                                            MAP_HEIGHT / 2 +
                                            (latToWorldY(lat, mapZoom) -
                                                centerWY);
                                        if (y < -20 || y > MAP_HEIGHT + 20) {
                                            return null;
                                        }
                                        return (
                                            <g
                                                key={`glat-${lat}`}
                                                style={{
                                                    pointerEvents: "none",
                                                }}
                                            >
                                                <line
                                                    x1={0}
                                                    x2={viewportWidth}
                                                    y1={y}
                                                    y2={y}
                                                    stroke="var(--map-grid)"
                                                    strokeWidth={
                                                        lat === 0 ? 1.4 : 0.8
                                                    }
                                                    strokeDasharray={
                                                        lat === 0
                                                            ? undefined
                                                            : "5 5"
                                                    }
                                                />
                                            </g>
                                        );
                                    })}
                                    {[-150, -120, -90, -60, -30, 0, 30, 60, 90, 120, 150].map(
                                        (lon) => {
                                            let dx =
                                                lonToWorldX(lon, mapZoom) -
                                                centerWX;
                                            if (dx > worldPixels / 2) {
                                                dx -= worldPixels;
                                            }
                                            if (dx < -worldPixels / 2) {
                                                dx += worldPixels;
                                            }
                                            const x = viewportWidth / 2 + dx;
                                            if (
                                                x < -20 ||
                                                x > viewportWidth + 20
                                            ) {
                                                return null;
                                            }
                                            return (
                                                <g
                                                    key={`glon-${lon}`}
                                                    style={{
                                                        pointerEvents: "none",
                                                    }}
                                                >
                                                    <line
                                                        x1={x}
                                                        x2={x}
                                                        y1={0}
                                                        y2={MAP_HEIGHT}
                                                        stroke="var(--map-grid)"
                                                        strokeWidth={0.8}
                                                        strokeDasharray="5 5"
                                                    />
                                                </g>
                                            );
                                        },
                                    )}

                                    {/* Natural Earth 110m countries (GPU-scaled Web Mercator, seamless world wrap) */}
                                    {[-worldPixels, 0, worldPixels].map(
                                        (wrapOffset) => {
                                            const scale =
                                                worldPixels / WORLD_NORM_SIZE;
                                            const tx =
                                                viewportWidth / 2 -
                                                centerWX +
                                                wrapOffset;
                                            const ty =
                                                MAP_HEIGHT / 2 - centerWY;
                                            return (
                                                <g
                                                    key={`ne-wrap-${wrapOffset}`}
                                                    transform={`translate(${tx.toFixed(2)}, ${ty.toFixed(2)}) scale(${scale.toFixed(6)})`}
                                                >
                                                    {WORLD_COUNTRIES_110M.map(
                                                        (country) => {
                                                            const isHov =
                                                                hoveredCountry ===
                                                                country.name;
                                                            return (
                                                                <path
                                                                    key={
                                                                        country.id
                                                                    }
                                                                    d={
                                                                        country.pathD
                                                                    }
                                                                    fill={
                                                                        isHov
                                                                            ? "var(--map-land-hover)"
                                                                            : "var(--map-land)"
                                                                    }
                                                                    stroke={
                                                                        isHov
                                                                            ? "var(--map-border-hover)"
                                                                            : "var(--map-border)"
                                                                    }
                                                                    strokeWidth={
                                                                        isHov
                                                                            ? 1.3
                                                                            : 0.75
                                                                    }
                                                                    strokeLinejoin="round"
                                                                    vectorEffect="non-scaling-stroke"
                                                                    onMouseEnter={() =>
                                                                        setHoveredCountry(
                                                                            country.name,
                                                                        )
                                                                    }
                                                                >
                                                                    <title>
                                                                        {
                                                                            country.name
                                                                        }
                                                                    </title>
                                                                </path>
                                                            );
                                                        },
                                                    )}
                                                </g>
                                            );
                                        },
                                    )}

                                    {/* Graticule labels on top so they stay legible */}
                                    {[-60, -30, 0, 30, 60].map((lat) => {
                                        const y =
                                            MAP_HEIGHT / 2 +
                                            (latToWorldY(lat, mapZoom) -
                                                centerWY);
                                        if (y < 14 || y > MAP_HEIGHT - 8) {
                                            return null;
                                        }
                                        return (
                                            <text
                                                key={`glat-lbl-${lat}`}
                                                x={10}
                                                y={y - 4}
                                                fill="var(--map-label)"
                                                fontSize={10}
                                                style={{
                                                    pointerEvents: "none",
                                                }}
                                            >
                                                {lat === 0
                                                    ? "0° Equator"
                                                    : `${Math.abs(lat)}°${lat > 0 ? "N" : "S"}`}
                                            </text>
                                        );
                                    })}
                                    {[-150, -120, -90, -60, -30, 0, 30, 60, 90, 120, 150].map(
                                        (lon) => {
                                            let dx =
                                                lonToWorldX(lon, mapZoom) -
                                                centerWX;
                                            if (dx > worldPixels / 2) {
                                                dx -= worldPixels;
                                            }
                                            if (dx < -worldPixels / 2) {
                                                dx += worldPixels;
                                            }
                                            const x = viewportWidth / 2 + dx;
                                            if (
                                                x < 48 ||
                                                x > viewportWidth - 24
                                            ) {
                                                return null;
                                            }
                                            return (
                                                <text
                                                    key={`glon-lbl-${lon}`}
                                                    x={x + 4}
                                                    y={16}
                                                    fill="var(--map-label)"
                                                    fontSize={10}
                                                    style={{
                                                        pointerEvents: "none",
                                                    }}
                                                >
                                                    {lon === 0
                                                        ? "0°"
                                                        : `${Math.abs(lon)}°${lon > 0 ? "E" : "W"}`}
                                                </text>
                                            );
                                        },
                                    )}
                                </svg>
                            )}

                            {/* Interactive GPS Cluster Pins */}
                            {projectedClusters.map(({ cluster: cl, x, y }) => {
                                const isSelected =
                                    selectedCluster?.id === cl.id;
                                const isHovered = hoveredCluster?.id === cl.id;
                                const diameter = Math.min(
                                    44,
                                    Math.max(
                                        24,
                                        Math.round(
                                            18 + Math.log10(cl.count + 1) * 9,
                                        ),
                                    ),
                                );
                                return (
                                    <button
                                        key={cl.id}
                                        type="button"
                                        title={`${cl.lat.toFixed(4)}, ${cl.lon.toFixed(4)} — ${cl.count.toLocaleString()} photo(s) (double-click to zoom in)`}
                                        onClick={(e) => {
                                            e.stopPropagation();
                                            setSelectedCluster(cl);
                                            setOffset(0);
                                        }}
                                        onDoubleClick={(e) => {
                                            e.stopPropagation();
                                            handleZoomToCluster(cl);
                                        }}
                                        onMouseEnter={() =>
                                            setHoveredCluster(cl)
                                        }
                                        onMouseLeave={() =>
                                            setHoveredCluster((prev) =>
                                                prev?.id === cl.id
                                                    ? null
                                                    : prev,
                                            )
                                        }
                                        style={{
                                            position: "absolute",
                                            left: `${x}px`,
                                            top: `${y}px`,
                                            transform:
                                                "translate(-50%, -50%)",
                                            width: `${diameter}px`,
                                            height: `${diameter}px`,
                                            borderRadius: "999px",
                                            border: isSelected
                                                ? "3px solid #ffffff"
                                                : "2px solid #ffffff",
                                            background: isSelected
                                                ? "#1d4ed8"
                                                : isHovered
                                                  ? "#2563eb"
                                                  : "rgba(37, 99, 235, 0.88)",
                                            color: "#ffffff",
                                            fontSize:
                                                cl.count >= 1000
                                                    ? "10px"
                                                    : "11px",
                                            fontWeight: 700,
                                            boxShadow: isSelected
                                                ? "0 0 0 3px rgba(29, 78, 216, 0.45), 0 4px 12px rgba(15, 23, 42, 0.35)"
                                                : "0 2px 8px rgba(15, 23, 42, 0.3)",
                                            cursor: "pointer",
                                            display: "flex",
                                            alignItems: "center",
                                            justifyContent: "center",
                                            padding: 0,
                                            zIndex: isSelected
                                                ? 20
                                                : isHovered
                                                  ? 15
                                                  : 10,
                                        }}
                                    >
                                        {cl.count >= 1000
                                            ? `${(cl.count / 1000).toFixed(1)}k`
                                            : cl.count}
                                    </button>
                                );
                            })}

                            {/* Floating Zoom & Fit Controls */}
                            <div
                                style={{
                                    position: "absolute",
                                    top: "12px",
                                    left: "12px",
                                    zIndex: 30,
                                    display: "flex",
                                    flexDirection: "column",
                                    gap: "6px",
                                }}
                            >
                                <div
                                    style={{
                                        display: "flex",
                                        flexDirection: "column",
                                        borderRadius: "8px",
                                        overflow: "hidden",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-surface)",
                                        boxShadow:
                                            "0 2px 8px rgba(15, 23, 42, 0.14)",
                                    }}
                                >
                                    <button
                                        type="button"
                                        aria-label="Zoom in"
                                        title="Zoom in"
                                        disabled={mapZoom >= MAX_ZOOM}
                                        onClick={() =>
                                            zoomAtPoint(mapZoom + 1)
                                        }
                                        style={mapControlBtnStyle}
                                    >
                                        +
                                    </button>
                                    <button
                                        type="button"
                                        aria-label="Zoom out"
                                        title="Zoom out"
                                        disabled={mapZoom <= MIN_ZOOM}
                                        onClick={() =>
                                            zoomAtPoint(mapZoom - 1)
                                        }
                                        style={{
                                            ...mapControlBtnStyle,
                                            borderTop: "1px solid var(--border)",
                                        }}
                                    >
                                        −
                                    </button>
                                </div>
                                <button
                                    type="button"
                                    title="Fit all geotagged photos in view"
                                    onClick={handleFitAll}
                                    style={{
                                        padding: "5px 9px",
                                        borderRadius: "8px",
                                        border: "1px solid var(--border-strong)",
                                        background: "var(--bg-surface)",
                                        color: "var(--text-primary)",
                                        fontSize: "11.5px",
                                        fontWeight: 600,
                                        cursor: "pointer",
                                        boxShadow:
                                            "0 2px 8px rgba(15, 23, 42, 0.14)",
                                    }}
                                >
                                    Fit All
                                </button>
                            </div>

                            {/* Attribution & Zoom Hint */}
                            <div
                                style={{
                                    position: "absolute",
                                    right: "10px",
                                    bottom: "8px",
                                    zIndex: 30,
                                    padding: "3px 8px",
                                    borderRadius: "6px",
                                    background: "var(--bg-surface)",
                                    fontSize: "11px",
                                    color: "var(--text-secondary)",
                                }}
                            >
                                {layerMode === "osm" ? (
                                    <>
                                        Map tiles ©{" "}
                                        <a
                                            href="https://www.openstreetmap.org/copyright"
                                            target="_blank"
                                            rel="noreferrer"
                                            style={{ color: "var(--link)" }}
                                        >
                                            OpenStreetMap contributors
                                        </a>
                                    </>
                                ) : (
                                    <>
                                        {hoveredCountry && (
                                            <strong
                                                style={{
                                                    color: "var(--text-primary)",
                                                    marginRight: "8px",
                                                }}
                                            >
                                                {hoveredCountry} ·
                                            </strong>
                                        )}
                                        Natural Earth 110m (Public Domain · 0
                                        external requests)
                                    </>
                                )}
                            </div>
                        </div>

                        {/* Quick-pick cluster chips + Zoom to selected */}
                        <div
                            style={{
                                display: "flex",
                                gap: "6px",
                                flexWrap: "wrap",
                                alignItems: "center",
                                marginTop: "12px",
                            }}
                        >
                            {data.clusters.slice(0, 16).map((cl) => (
                                <button
                                    key={cl.id}
                                    type="button"
                                    className={
                                        selectedCluster?.id === cl.id
                                            ? "bilder-inspector-tab is-active"
                                            : "bilder-inspector-tab"
                                    }
                                    onClick={() => {
                                        setSelectedCluster(cl);
                                        setOffset(0);
                                        setCenterLat(cl.lat);
                                        setCenterLon(cl.lon);
                                    }}
                                    onDoubleClick={() =>
                                        handleZoomToCluster(cl)
                                    }
                                >
                                    {cl.lat.toFixed(2)}°, {cl.lon.toFixed(2)}° (
                                    {cl.count.toLocaleString()})
                                </button>
                            ))}
                        </div>
                    </div>

                    {selectedCluster && photosResult && (
                        <>
                            <div
                                style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "center",
                                    flexWrap: "wrap",
                                    gap: "10px",
                                    fontSize: "13.5px",
                                    color: "var(--text-secondary)",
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
                                    <span>
                                        Cluster{" "}
                                        <strong style={monoStyle}>
                                            {selectedCluster.lat.toFixed(4)},{" "}
                                            {selectedCluster.lon.toFixed(4)}
                                        </strong>{" "}
                                        —{" "}
                                        <strong>
                                            {photosResult.total.toLocaleString()}
                                        </strong>{" "}
                                        photo(s)
                                        {selectedCluster.min_date &&
                                        selectedCluster.max_date
                                            ? ` (${selectedCluster.min_date.slice(0, 10)} → ${selectedCluster.max_date.slice(0, 10)})`
                                            : ""}
                                    </span>
                                    {mapZoom < MAX_ZOOM && (
                                        <button
                                            type="button"
                                            onClick={() =>
                                                handleZoomToCluster(
                                                    selectedCluster,
                                                )
                                            }
                                            style={{
                                                ...buttonStyle,
                                                padding: "4px 10px",
                                                fontSize: "12px",
                                            }}
                                        >
                                            Zoom into Cluster ⊕
                                        </button>
                                    )}
                                </div>

                                {photosResult.total > PAGE_SIZE && (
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
                                            disabled={
                                                offset + PAGE_SIZE >=
                                                photosResult.total
                                            }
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

                            <PhotoGallery
                                photos={photosResult.photos}
                                collections={collections}
                                onChanged={() => setReloadTick((t) => t + 1)}
                            />
                        </>
                    )}
                </div>
            )}
        </section>
    );
}

const mapControlBtnStyle = {
    width: "34px",
    height: "32px",
    border: "none",
    background: "var(--bg-surface)",
    color: "var(--text-primary)",
    fontSize: "18px",
    fontWeight: 700,
    cursor: "pointer",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
};

export default MapView;
