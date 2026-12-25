import initSqlJs, { type Database } from "sql.js";
import sqlWasmUrl from "sql.js/dist/sql-wasm.wasm?url";
import type {
  HealthInfo,
  LatestScan,
  Overview,
  SourceStatus,
  SystemInfo,
} from "./client";

let dbInstance: Database | null = null;
let initPromise: Promise<Database> | null = null;

/**
 * Initialize sql.js and load the in-memory database from bilder.db.
 */
export async function getWasmDatabase(): Promise<Database> {
  if (dbInstance) {
    return dbInstance;
  }

  if (initPromise) {
    return initPromise;
  }

  initPromise = (async () => {
    const wasmResponse = await fetch(sqlWasmUrl);
    if (!wasmResponse.ok) {
      throw new Error(
        `Failed to load sql-wasm.wasm from ${sqlWasmUrl} (${wasmResponse.status} ${wasmResponse.statusText})`
      );
    }
    const wasmBinary = await wasmResponse.arrayBuffer();

    const SQL = await initSqlJs({ wasmBinary });

    const baseUrl = import.meta.env.BASE_URL.endsWith("/")
      ? import.meta.env.BASE_URL
      : `${import.meta.env.BASE_URL}/`;

    const dbUrl = `${baseUrl}bilder.db?t=${Date.now()}`;
    const dbResponse = await fetch(dbUrl, { cache: "no-cache" });
    if (!dbResponse.ok) {
      throw new Error(
        `Failed to load database from ${dbUrl} (${dbResponse.status} ${dbResponse.statusText})`
      );
    }

    const buffer = await dbResponse.arrayBuffer();
    const db = new SQL.Database(new Uint8Array(buffer));
    dbInstance = db;
    return db;
  })();

  return initPromise;
}

function getCount(db: Database, table: string): number {
  try {
    const result = db.exec(`SELECT count(*) FROM ${table}`);
    if (result.length > 0 && result[0].values.length > 0) {
      return Number(result[0].values[0][0]);
    }
  } catch (err) {
    console.warn(`Could not count table ${table}:`, err);
    return 0;
  }
  return 0;
}

function queryScans(db: Database, limit: number): LatestScan[] {
  try {
    const scanQuery = `
      SELECT
          scan_session.id,
          scan_session.started_at,
          scan_session.completed_at,
          scan_session.status,
          scan_session.scan_root,
          scan_session.scanner_version,
          source.name AS source_name
      FROM scan_session
      JOIN source
          ON source.id = scan_session.source_id
      ORDER BY scan_session.id DESC
      LIMIT ${limit}
    `;

    const scanResult = db.exec(scanQuery);
    if (scanResult.length === 0) {
      return [];
    }

    const cols = scanResult[0].columns;
    return scanResult[0].values.map((row) => {
      const scanObj: Record<string, unknown> = {};
      cols.forEach((col, idx) => {
        scanObj[col] = row[idx];
      });
      return scanObj as unknown as LatestScan;
    });
  } catch (err) {
    console.warn("Could not retrieve scan sessions:", err);
    return [];
  }
}

/**
 * Executes queries against in-browser SQLite matching the FastAPI /api/overview endpoint.
 */
export async function getWasmOverview(): Promise<Overview> {
  const db = await getWasmDatabase();

  const counts = {
    sources: getCount(db, "source"),
    scan_sessions: getCount(db, "scan_session"),
    file_versions: getCount(db, "file_version"),
    source_copies: getCount(db, "source_copy"),
    file_observations: getCount(db, "file_observation"),
  };

  const scans = queryScans(db, 1);

  return {
    database: "bilder.db (In-Browser SQLite WASM)",
    counts,
    latest_scan: scans[0] ?? null,
  };
}

export async function getWasmScans(): Promise<{ scans: LatestScan[] }> {
  const db = await getWasmDatabase();
  return { scans: queryScans(db, 50) };
}

export async function getWasmSourceStatus(): Promise<SourceStatus> {
  return {
    configured: false,
    source_type: "wasm-demo",
    name: "Static Demo Mode",
    target: "bilder.db (read-only browser snapshot)",
    username: null,
    credentials_configured: false,
    read_only_mode: true,
    connected: false,
    message:
      "Live NAS/SMB source connections are only available when running the self-hosted Bilder backend.",
    checked_at: null,
    latency_ms: null,
  };
}

export async function getWasmSystemInfo(): Promise<SystemInfo> {
  return {
    application: "bilder",
    version: "0.2.2",
    database: "bilder.db (In-Browser SQLite WASM)",
    base_path: import.meta.env.BASE_URL || "/bilder/",
    static_ui_enabled: true,
    source: await getWasmSourceStatus(),
  };
}

/**
 * Health check for the in-browser WASM engine.
 */
export async function getWasmHealth(): Promise<HealthInfo> {
  await getWasmDatabase();
  return {
    status: "ok",
    application: "bilder",
    version: "0.2.2",
    mode: "in-browser-sqlite",
  };
}
