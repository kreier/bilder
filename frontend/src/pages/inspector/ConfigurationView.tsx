import { useEffect, useState } from "react";

import { getSystemInfo, type SystemInfo } from "../../api/client";
import {
    getInspectorConfiguration,
    type ConfigurationViewResponse,
    type InspectorDataset,
} from "../../api/inspector";
import {
    cardStyle,
    EmptyState,
    EntityLink,
    ErrorBanner,
    formatTimestamp,
    HashChip,
    JsonBlock,
    monoStyle,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
    type NavigateInspectorFn,
} from "./shared";

interface ConfigurationViewProps {
    dataset: InspectorDataset;
    onNavigate: NavigateInspectorFn;
}

export function ConfigurationView({
    dataset,
    onNavigate,
}: ConfigurationViewProps) {
    const [config, setConfig] = useState<ConfigurationViewResponse | null>(null);
    const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        Promise.all([getInspectorConfiguration(dataset), getSystemInfo()])
            .then(([cfgRes, sysRes]) => {
                if (active) {
                    setError(null);
                    setConfig(cfgRes);
                    setSystemInfo(sysRes);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load configuration view.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset]);

    if (error) {
        return <ErrorBanner message={error} />;
    }

    if (!config) {
        return <p style={{ color: "var(--text-muted)" }}>Loading configuration…</p>;
    }

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
            {systemInfo && (
                <section style={cardStyle}>
                    <h2 style={{ margin: "0 0 12px", fontSize: "16px" }}>
                        Effective Runtime System Configuration
                    </h2>
                    <dl
                        style={{
                            display: "grid",
                            gridTemplateColumns: "max-content 1fr",
                            gap: "8px 20px",
                            margin: 0,
                            fontSize: "13.5px",
                        }}
                    >
                        <dt style={{ color: "var(--text-muted)" }}>Bilder Version</dt>
                        <dd style={{ margin: 0, ...monoStyle }}>
                            v{systemInfo.version}
                        </dd>

                        <dt style={{ color: "var(--text-muted)" }}>Primary Database</dt>
                        <dd style={{ margin: 0, ...monoStyle }}>
                            {systemInfo.database}
                        </dd>

                        <dt style={{ color: "var(--text-muted)" }}>Catalogue DB</dt>
                        <dd style={{ margin: 0, ...monoStyle }}>
                            {systemInfo.catalog_database ?? "Not configured (using built-in synthetic validation fixture)"}
                        </dd>

                        <dt style={{ color: "var(--text-muted)" }}>Active Source</dt>
                        <dd style={{ margin: 0 }}>
                            {systemInfo.source.name} ({systemInfo.source.source_type}
                            {systemInfo.source.read_only_mode ? ", read-only" : ""})
                        </dd>
                    </dl>
                </section>
            )}

            {config.database_structure && (
                <section>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "baseline",
                            gap: "12px",
                            flexWrap: "wrap",
                            marginBottom: "10px",
                        }}
                    >
                        <h2 style={{ margin: 0, fontSize: "16px" }}>
                            SQLite Embedded Structure (
                            {config.database_structure.table_count} tables ·{" "}
                            {config.database_structure.total_rows.toLocaleString()}{" "}
                            rows)
                        </h2>
                        <div
                            style={{
                                fontSize: "12px",
                                color: "var(--text-muted)",
                                ...monoStyle,
                            }}
                        >
                            SQLite {config.database_structure.sqlite_version} ·{" "}
                            {config.database_structure.page_count.toLocaleString()}{" "}
                            pages ×{" "}
                            {config.database_structure.page_size.toLocaleString()}{" "}
                            B (
                            {(
                                config.database_structure.allocated_bytes / 1024
                            ).toLocaleString(undefined, {
                                maximumFractionDigits: 1,
                            })}{" "}
                            KB) · {config.database_structure.index_count}{" "}
                            indexes · journal:{" "}
                            {config.database_structure.journal_mode}
                            {config.database_structure.freelist_count > 0
                                ? ` · ${config.database_structure.freelist_count} free pages`
                                : ""}
                        </div>
                    </div>

                    <div style={{ ...tableCardStyle, overflowX: "auto" }}>
                        <table style={tableStyle}>
                            <thead>
                                <tr>
                                    <th style={thStyle}>Table</th>
                                    <th style={{ ...thStyle, textAlign: "right" }}>
                                        Rows
                                    </th>
                                    <th style={{ ...thStyle, textAlign: "right" }}>
                                        Cols / Idx
                                    </th>
                                    {config.database_structure
                                        .dbstat_available && (
                                        <>
                                            <th
                                                style={{
                                                    ...thStyle,
                                                    textAlign: "right",
                                                }}
                                            >
                                                Table KB
                                            </th>
                                            <th
                                                style={{
                                                    ...thStyle,
                                                    textAlign: "right",
                                                }}
                                            >
                                                Index KB
                                            </th>
                                            <th
                                                style={{
                                                    ...thStyle,
                                                    textAlign: "right",
                                                }}
                                            >
                                                Total KB
                                            </th>
                                            <th style={thStyle}>Share</th>
                                        </>
                                    )}
                                </tr>
                            </thead>
                            <tbody>
                                {(() => {
                                    const allocBytes = Math.max(
                                        1,
                                        config.database_structure
                                            .allocated_bytes,
                                    );
                                    return config.database_structure.tables.map(
                                        (tbl) => {
                                            const sharePct =
                                                tbl.total_bytes !== null
                                                    ? (tbl.total_bytes /
                                                          allocBytes) *
                                                      100
                                                    : 0;
                                            return (
                                                <tr key={tbl.name}>
                                                    <td
                                                        style={{
                                                            ...tdStyle,
                                                            ...monoStyle,
                                                            fontWeight: 600,
                                                        }}
                                                        title={`Columns: ${tbl.columns.join(", ")}`}
                                                    >
                                                        {tbl.name}
                                                    </td>
                                                    <td
                                                        style={{
                                                            ...tdStyle,
                                                            ...monoStyle,
                                                            textAlign: "right",
                                                        }}
                                                    >
                                                        {tbl.row_count.toLocaleString()}
                                                    </td>
                                                    <td
                                                        style={{
                                                            ...tdStyle,
                                                            ...monoStyle,
                                                            textAlign: "right",
                                                            color: "var(--text-muted)",
                                                        }}
                                                    >
                                                        {tbl.column_count} /{" "}
                                                        {tbl.index_count}
                                                    </td>
                                                    {config.database_structure
                                                        ?.dbstat_available && (
                                                        <>
                                                            <td
                                                                style={{
                                                                    ...tdStyle,
                                                                    ...monoStyle,
                                                                    textAlign:
                                                                        "right",
                                                                    color: "var(--text-secondary)",
                                                                }}
                                                            >
                                                                {tbl.table_bytes !==
                                                                null
                                                                    ? (
                                                                          tbl.table_bytes /
                                                                          1024
                                                                      ).toLocaleString(
                                                                          undefined,
                                                                          {
                                                                              maximumFractionDigits: 1,
                                                                          },
                                                                      )
                                                                    : "—"}
                                                            </td>
                                                            <td
                                                                style={{
                                                                    ...tdStyle,
                                                                    ...monoStyle,
                                                                    textAlign:
                                                                        "right",
                                                                    color: "var(--text-secondary)",
                                                                }}
                                                            >
                                                                {tbl.index_bytes !==
                                                                null
                                                                    ? (
                                                                          tbl.index_bytes /
                                                                          1024
                                                                      ).toLocaleString(
                                                                          undefined,
                                                                          {
                                                                              maximumFractionDigits: 1,
                                                                          },
                                                                      )
                                                                    : "—"}
                                                            </td>
                                                            <td
                                                                style={{
                                                                    ...tdStyle,
                                                                    ...monoStyle,
                                                                    textAlign:
                                                                        "right",
                                                                    fontWeight: 700,
                                                                }}
                                                            >
                                                                {tbl.total_bytes !==
                                                                null
                                                                    ? (
                                                                          tbl.total_bytes /
                                                                          1024
                                                                      ).toLocaleString(
                                                                          undefined,
                                                                          {
                                                                              maximumFractionDigits: 1,
                                                                          },
                                                                      )
                                                                    : "—"}
                                                            </td>
                                                            <td
                                                                style={{
                                                                    ...tdStyle,
                                                                    minWidth:
                                                                        "110px",
                                                                }}
                                                            >
                                                                <div
                                                                    style={{
                                                                        display:
                                                                            "flex",
                                                                        alignItems:
                                                                            "center",
                                                                        gap: "6px",
                                                                    }}
                                                                >
                                                                    <div
                                                                        style={{
                                                                            flex: 1,
                                                                            height: "6px",
                                                                            borderRadius:
                                                                                "999px",
                                                                            background:
                                                                                "#f1f5f9",
                                                                            overflow:
                                                                                "hidden",
                                                                        }}
                                                                    >
                                                                        <div
                                                                            style={{
                                                                                width: `${Math.min(100, Math.max(sharePct > 0 ? 2 : 0, sharePct))}%`,
                                                                                height: "100%",
                                                                                background:
                                                                                    "#2563eb",
                                                                            }}
                                                                        />
                                                                    </div>
                                                                    <span
                                                                        style={{
                                                                            fontSize:
                                                                                "11px",
                                                                            color: "var(--text-muted)",
                                                                            minWidth:
                                                                                "34px",
                                                                            textAlign:
                                                                                "right",
                                                                        }}
                                                                    >
                                                                        {sharePct.toFixed(
                                                                            1,
                                                                        )}
                                                                        %
                                                                    </span>
                                                                </div>
                                                            </td>
                                                        </>
                                                    )}
                                                </tr>
                                            );
                                        },
                                    );
                                })()}
                            </tbody>
                        </table>
                    </div>
                </section>
            )}

            <section>
                <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Configured ScanRoot Policies ({config.scan_roots.length})
                </h2>
                {config.scan_roots.length === 0 ? (
                    <EmptyState message="No ScanRoot configurations found." />
                ) : (
                    <div
                        style={{
                            display: "grid",
                            gridTemplateColumns:
                                "repeat(auto-fit, minmax(340px, 1fr))",
                            gap: "16px",
                        }}
                    >
                        {config.scan_roots.map((root) => (
                            <div key={root.id} style={cardStyle}>
                                <div
                                    style={{
                                        display: "flex",
                                        justifyContent: "space-between",
                                        alignItems: "center",
                                        gap: "8px",
                                        marginBottom: "10px",
                                        flexWrap: "wrap",
                                    }}
                                >
                                    <EntityLink
                                        label={
                                            root.label
                                                ? `#${root.id} ${root.label}`
                                                : `Root #${root.id}`
                                        }
                                        onClick={() =>
                                            onNavigate("scan-roots", root.id)
                                        }
                                    />
                                    <StatusBadge
                                        value={
                                            root.is_active ? "active" : "retired"
                                        }
                                        label={
                                            root.is_active ? "Active" : "Retired"
                                        }
                                    />
                                </div>
                                <div
                                    style={{
                                        ...monoStyle,
                                        color: "var(--text-secondary)",
                                        marginBottom: "10px",
                                        overflowWrap: "anywhere",
                                    }}
                                >
                                    {root.path}
                                </div>
                                {root.config_hash && (
                                    <div style={{ marginBottom: "10px" }}>
                                        <span
                                            style={{
                                                fontSize: "12px",
                                                color: "var(--text-muted)",
                                                marginRight: "8px",
                                            }}
                                        >
                                            Hash:
                                        </span>
                                        <HashChip sha256={root.config_hash} />
                                    </div>
                                )}
                                <JsonBlock
                                    data={root.config}
                                    emptyLabel="No config_json stored."
                                />
                            </div>
                        ))}
                    </div>
                )}
            </section>

            <section>
                <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Historical ScanRun Configuration Snapshots (
                    {config.historical_snapshots.length})
                </h2>
                {config.historical_snapshots.length === 0 ? (
                    <EmptyState message="No historical ScanRun configuration snapshots recorded." />
                ) : (
                    <div
                        style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: "14px",
                        }}
                    >
                        {config.historical_snapshots.map((snap) => (
                            <div key={snap.config_hash} style={cardStyle}>
                                <div
                                    style={{
                                        display: "flex",
                                        justifyContent: "space-between",
                                        alignItems: "center",
                                        gap: "12px",
                                        marginBottom: "12px",
                                        flexWrap: "wrap",
                                    }}
                                >
                                    <div>
                                        <span
                                            style={{
                                                fontSize: "12px",
                                                fontWeight: 700,
                                                color: "var(--text-muted)",
                                                textTransform: "uppercase",
                                                letterSpacing: "0.05em",
                                                marginRight: "8px",
                                            }}
                                        >
                                            Config Hash
                                        </span>
                                        <HashChip sha256={snap.config_hash} full />
                                    </div>
                                    <span
                                        style={{
                                            fontSize: "12.5px",
                                            color: "var(--text-muted)",
                                        }}
                                    >
                                        Used by {snap.scan_runs.length} ScanRun(s)
                                    </span>
                                </div>

                                <div
                                    style={{
                                        display: "flex",
                                        flexWrap: "wrap",
                                        gap: "8px",
                                        marginBottom: "12px",
                                    }}
                                >
                                    {snap.scan_runs.map((run) => (
                                        <div
                                            key={run.id}
                                            style={{
                                                display: "inline-flex",
                                                alignItems: "center",
                                                gap: "6px",
                                                padding: "4px 8px",
                                                borderRadius: "7px",
                                                background: "var(--bg-subtle)",
                                                border: "1px solid var(--border)",
                                                fontSize: "12px",
                                            }}
                                        >
                                            <EntityLink
                                                label={`Run #${run.id}`}
                                                onClick={() =>
                                                    onNavigate(
                                                        "scan-runs",
                                                        run.id,
                                                    )
                                                }
                                            />
                                            <StatusBadge value={run.status} />
                                            <span style={{ color: "var(--text-muted)" }}>
                                                {run.scan_root_label ??
                                                    `Root #${run.scan_root_id}`}{" "}
                                                · {formatTimestamp(run.started_at)}
                                            </span>
                                        </div>
                                    ))}
                                </div>

                                <JsonBlock data={snap.config_snapshot} />
                            </div>
                        ))}
                    </div>
                )}
            </section>
        </div>
    );
}
