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
        return <p style={{ color: "#64748b" }}>Loading configuration…</p>;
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
                        <dt style={{ color: "#64748b" }}>Bilder Version</dt>
                        <dd style={{ margin: 0, ...monoStyle }}>
                            v{systemInfo.version}
                        </dd>

                        <dt style={{ color: "#64748b" }}>Primary Database</dt>
                        <dd style={{ margin: 0, ...monoStyle }}>
                            {systemInfo.database}
                        </dd>

                        <dt style={{ color: "#64748b" }}>Phase 2 Catalogue DB</dt>
                        <dd style={{ margin: 0, ...monoStyle }}>
                            {systemInfo.catalog_database ?? "Not configured (using built-in synthetic validation fixture)"}
                        </dd>

                        <dt style={{ color: "#64748b" }}>Active Source</dt>
                        <dd style={{ margin: 0 }}>
                            {systemInfo.source.name} ({systemInfo.source.source_type}
                            {systemInfo.source.read_only_mode ? ", read-only" : ""})
                        </dd>
                    </dl>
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
                                        color: "#475569",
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
                                                color: "#64748b",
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
                                                color: "#64748b",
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
                                            color: "#64748b",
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
                                                background: "#f8fafc",
                                                border: "1px solid #e2e8f0",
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
                                            <span style={{ color: "#64748b" }}>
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
