import countriesAtlas from "world-atlas/countries-110m.json";

export const WORLD_NORM_SIZE = 1000;

export interface WorldCountry {
    id: string;
    name: string;
    /** Pre-projected Web Mercator SVG path string in [0..WORLD_NORM_SIZE] space. */
    pathD: string;
}

function projectMercatorNorm(lon: number, lat: number): [number, number] {
    const clampedLat = Math.max(-82, Math.min(82, lat));
    const nx = ((lon + 180) / 360) * WORLD_NORM_SIZE;
    const rad = (clampedLat * Math.PI) / 180;
    const merc = Math.log(Math.tan(rad) + 1 / Math.cos(rad));
    const ny = ((1 - merc / Math.PI) / 2) * WORLD_NORM_SIZE;
    return [nx, ny];
}

function ringsToSvgPath(
    rings: ReadonlyArray<ReadonlyArray<readonly [number, number]>>,
): string {
    const parts: string[] = [];
    for (const ring of rings) {
        if (ring.length < 3) continue;
        const cmds: string[] = [];
        for (let i = 0; i < ring.length; i++) {
            const [nx, ny] = projectMercatorNorm(ring[i][0], ring[i][1]);
            cmds.push(
                `${i === 0 ? "M" : "L"}${nx.toFixed(2)},${ny.toFixed(2)}`,
            );
        }
        cmds.push("Z");
        parts.push(cmds.join(""));
    }
    return parts.join(" ");
}

interface TopoGeometry {
    type: "Polygon" | "MultiPolygon" | string;
    id?: string | number;
    properties?: { name?: string };
    arcs?: number[][] | number[][][];
}

interface TopoAtlas {
    transform: {
        scale: [number, number];
        translate: [number, number];
    };
    arcs: number[][][];
    objects: {
        countries: {
            geometries: TopoGeometry[];
        };
    };
}

function decodeWorldCountries(): WorldCountry[] {
    const atlas = countriesAtlas as unknown as TopoAtlas;
    const [sx, sy] = atlas.transform.scale;
    const [tx, ty] = atlas.transform.translate;

    // 1. Delta-decode quantized TopoJSON arcs into [lon, lat] degrees
    const decodedArcs: Array<Array<readonly [number, number]>> = atlas.arcs.map(
        (arc) => {
            let x = 0;
            let y = 0;
            const pts: Array<readonly [number, number]> = new Array(arc.length);
            for (let i = 0; i < arc.length; i++) {
                x += arc[i][0];
                y += arc[i][1];
                pts[i] = [x * sx + tx, y * sy + ty] as const;
            }
            return pts;
        },
    );

    const buildRing = (
        arcIndices: number[],
    ): ReadonlyArray<readonly [number, number]> => {
        const raw: Array<readonly [number, number]> = [];
        for (const idx of arcIndices) {
            const arc = idx < 0 ? decodedArcs[~idx] : decodedArcs[idx];
            if (!arc || arc.length === 0) continue;
            if (idx < 0) {
                const start = raw.length > 0 ? arc.length - 2 : arc.length - 1;
                for (let i = start; i >= 0; i--) {
                    raw.push(arc[i]);
                }
            } else {
                const start = raw.length > 0 ? 1 : 0;
                for (let i = start; i < arc.length; i++) {
                    raw.push(arc[i]);
                }
            }
        }
        if (raw.length < 3) return raw;

        // Unwrap antimeridian crossings (e.g. Russia Chukotka, Fiji) so rings stay
        // contiguous when projected linearly in Web Mercator, while preserving
        // polar-spanning rings (Antarctica) that legitimately circle all 360°.
        const unwrapped: Array<readonly [number, number]> = [raw[0]];
        let offset = 0;
        let jumped = false;
        for (let i = 1; i < raw.length; i++) {
            const prevLon = raw[i - 1][0];
            const curLon = raw[i][0];
            const diff = curLon - prevLon;
            if (diff > 180) {
                offset -= 360;
                jumped = true;
            } else if (diff < -180) {
                offset += 360;
                jumped = true;
            }
            unwrapped.push([curLon + offset, raw[i][1]] as const);
        }

        if (!jumped) return raw;
        const closeDelta = Math.abs(
            unwrapped[unwrapped.length - 1][0] - unwrapped[0][0],
        );
        // Only use unwrapped coordinates if the ring actually closes back onto itself
        return closeDelta < 10 ? unwrapped : raw;
    };

    const countries: WorldCountry[] = [];
    for (const geom of atlas.objects.countries.geometries) {
        if (!geom.arcs) continue;
        const rings: Array<ReadonlyArray<readonly [number, number]>> = [];
        if (geom.type === "Polygon") {
            const poly = geom.arcs as number[][];
            for (const ring of poly) {
                const pts = buildRing(ring);
                if (pts.length >= 3) rings.push(pts);
            }
        } else if (geom.type === "MultiPolygon") {
            const multi = geom.arcs as number[][][];
            for (const poly of multi) {
                for (const ring of poly) {
                    const pts = buildRing(ring);
                    if (pts.length >= 3) rings.push(pts);
                }
            }
        }
        if (rings.length > 0) {
            const pathD = ringsToSvgPath(rings);
            if (pathD) {
                countries.push({
                    id: String(geom.id ?? countries.length),
                    name: geom.properties?.name || "Unknown",
                    pathD,
                });
            }
        }
    }

    return countries;
}

/**
 * Decoded Natural Earth 110m world country boundaries (CC0 / Public Domain,
 * 177 countries, bundled offline with zero external network requests).
 */
export const WORLD_COUNTRIES_110M: ReadonlyArray<WorldCountry> =
    decodeWorldCountries();
