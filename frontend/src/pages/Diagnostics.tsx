import { useCallback, useEffect, useState } from "react";

import {
    connectSource,
    getHealth,
    type HealthInfo,
    type SourceStatus,
} from "../api/client";

function Diagnostics() {
    const [health, setHealth] = useState<HealthInfo | null>(null);
    const [source, setSource] = useState<SourceStatus | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [running, setRunning] = useState(false);

    const runChecks = useCallback(async () => {
        setRunning(true);
        setError(null);
        try {
            const [healthResult, sourceResult] = await Promise.all([
                getHealth(),
                connectSource(),
            ]);
            setHealth(healthResult);
            setSource(sourceResult);
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Diagnostic check failed.",
            );
        } finally {
            setRunning(false);
        }
    }, []);

    useEffect(() => {
        let active = true;
        Promise.all([getHealth(), connectSource()])
            .then(([healthResult, sourceResult]) => {
                if (!active) {
                    return;
                }
                setHealth(healthResult);
                setSource(sourceResult);
            })
            .catch((err: unknown) => {
                if (!active) {
                    return;
                }
                setError(
                    err instanceof Error
                        ? err.message
                        : "Diagnostic check failed.",
                );
            });
        return () => {
            active = false;
        };
    }, []);

    return (
        <section>
            <div
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "16px",
                    marginBottom: "28px",
                    flexWrap: "wrap",
                }}
            >
                <div>
                    <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                        Diagnostics
                    </h1>
                    <p style={{ marginTop: "8px", color: "#5f6368" }}>
                        Live API health and read-only source connectivity
                        verification.
                    </p>
                </div>

                <button
                    type="button"
                    onClick={() => void runChecks()}
                    disabled={running}
                    style={{
                        padding: "9px 16px",
                        borderRadius: "7px",
                        border: "1px solid #dadce0",
                        background: "#ffffff",
                        color: "#202124",
                        fontWeight: 600,
                        fontSize: "14px",
                        cursor: running ? "wait" : "pointer",
                    }}
                >
                    {running ? "Checking…" : "Re-run Checks"}
                </button>
            </div>

            {error && (
                <div
                    style={{
                        padding: "14px 16px",
                        borderRadius: "8px",
                        background: "#fce8e6",
                        color: "#a50e0e",
                        marginBottom: "20px",
                    }}
                >
                    {error}
                </div>
            )}

            <div
                style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                    gap: "16px",
                }}
            >
                <div
                    style={{
                        background: "#ffffff",
                        border: "1px solid #dfe1e5",
                        borderRadius: "10px",
                        padding: "20px",
                    }}
                >
                    <h2 style={{ marginTop: 0, fontSize: "16px" }}>
                        Backend API Health
                    </h2>
                    <p style={{ margin: 0, fontSize: "14px", color: "#3c4043" }}>
                        Status: <strong>{health?.status ?? "Checking…"}</strong>
                    </p>
                    {health?.version && (
                        <p
                            style={{
                                margin: "6px 0 0",
                                fontSize: "13px",
                                color: "#5f6368",
                            }}
                        >
                            Version: {health.version}
                            {health.mode ? ` (${health.mode})` : ""}
                        </p>
                    )}
                </div>

                <div
                    style={{
                        background: "#ffffff",
                        border: "1px solid #dfe1e5",
                        borderRadius: "10px",
                        padding: "20px",
                    }}
                >
                    <h2 style={{ marginTop: 0, fontSize: "16px" }}>
                        Source Connectivity
                    </h2>
                    <p style={{ margin: 0, fontSize: "14px", color: "#3c4043" }}>
                        Status:{" "}
                        <strong>
                            {source
                                ? source.connected
                                    ? "Connected"
                                    : "Not connected"
                                : "Checking…"}
                        </strong>
                    </p>
                    {source && (
                        <p
                            style={{
                                margin: "6px 0 0",
                                fontSize: "13px",
                                color: "#5f6368",
                            }}
                        >
                            {source.message}
                        </p>
                    )}
                </div>
            </div>
        </section>
    );
}

export default Diagnostics;
