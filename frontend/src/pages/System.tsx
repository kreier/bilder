import { useEffect, useState } from "react";

import { getSystemInfo, type SystemInfo } from "../api/client";

function System() {
    const [info, setInfo] = useState<SystemInfo | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        getSystemInfo()
            .then(setInfo)
            .catch((err: unknown) => {
                setError(
                    err instanceof Error
                        ? err.message
                        : "Could not load system information.",
                );
            });
    }, []);

    return (
        <section>
            <div style={{ marginBottom: "28px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    System
                </h1>
                <p style={{ marginTop: "8px", color: "#5f6368" }}>
                    Sanitized runtime configuration (credentials are never
                    exposed).
                </p>
            </div>

            {error && (
                <div
                    style={{
                        padding: "14px 16px",
                        borderRadius: "8px",
                        background: "#fce8e6",
                        color: "#a50e0e",
                    }}
                >
                    {error}
                </div>
            )}

            {!error && !info && <p>Loading system information…</p>}

            {!error && info && (
                <section
                    style={{
                        background: "#ffffff",
                        border: "1px solid #dfe1e5",
                        borderRadius: "10px",
                        padding: "24px",
                    }}
                >
                    <dl
                        style={{
                            display: "grid",
                            gridTemplateColumns: "max-content 1fr",
                            gap: "10px 24px",
                            margin: 0,
                            fontSize: "14px",
                        }}
                    >
                        <dt style={{ color: "#5f6368" }}>Application</dt>
                        <dd style={{ margin: 0 }}>{info.application}</dd>

                        <dt style={{ color: "#5f6368" }}>Version</dt>
                        <dd style={{ margin: 0 }}>{info.version}</dd>

                        <dt style={{ color: "#5f6368" }}>Database</dt>
                        <dd
                            style={{
                                margin: 0,
                                fontFamily:
                                    "ui-monospace, SFMono-Regular, Menlo, monospace",
                            }}
                        >
                            {info.database}
                        </dd>

                        <dt style={{ color: "#5f6368" }}>Base Path</dt>
                        <dd
                            style={{
                                margin: 0,
                                fontFamily:
                                    "ui-monospace, SFMono-Regular, Menlo, monospace",
                            }}
                        >
                            {info.base_path}
                        </dd>

                        <dt style={{ color: "#5f6368" }}>Source Type</dt>
                        <dd style={{ margin: 0 }}>{info.source.source_type}</dd>

                        <dt style={{ color: "#5f6368" }}>Source Target</dt>
                        <dd
                            style={{
                                margin: 0,
                                fontFamily:
                                    "ui-monospace, SFMono-Regular, Menlo, monospace",
                                overflowWrap: "anywhere",
                            }}
                        >
                            {info.source.target || "—"}
                        </dd>

                        <dt style={{ color: "#5f6368" }}>Source Access Mode</dt>
                        <dd style={{ margin: 0 }}>
                            {info.source.read_only_mode ? "Read-only" : "Read/Write"}
                        </dd>
                    </dl>
                </section>
            )}
        </section>
    );
}

export default System;
