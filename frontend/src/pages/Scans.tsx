import { useEffect, useState } from "react";

import { getScans, type LatestScan } from "../api/client";

function Scans() {
    const [scans, setScans] = useState<LatestScan[] | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        getScans()
            .then((result) => setScans(result.scans))
            .catch((err: unknown) => {
                setError(
                    err instanceof Error
                        ? err.message
                        : "Could not load scan sessions.",
                );
            });
    }, []);

    return (
        <section>
            <div style={{ marginBottom: "28px" }}>
                <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                    Scans
                </h1>
                <p style={{ marginTop: "8px", color: "var(--text-muted)" }}>
                    Recorded scan sessions stored in the SQLite catalogue.
                </p>
            </div>

            {error && (
                <div
                    style={{
                        padding: "14px 16px",
                        borderRadius: "8px",
                        background: "var(--err-bg)",
                        color: "var(--err-fg)",
                    }}
                >
                    {error}
                </div>
            )}

            {!error && scans === null && <p>Loading scan history…</p>}

            {!error && scans !== null && scans.length === 0 && (
                <div
                    style={{
                        background: "var(--bg-surface)",
                        border: "1px dashed #c4c7c5",
                        borderRadius: "10px",
                        padding: "28px",
                        color: "var(--text-muted)",
                        fontSize: "14px",
                    }}
                >
                    No scan runs have been recorded yet. Open{" "}
                    <strong>Browse</strong> to connect your source and scan your
                    first folder.
                </div>
            )}

            {!error && scans !== null && scans.length > 0 && (
                <div
                    style={{
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border)",
                        borderRadius: "10px",
                        overflowX: "auto",
                    }}
                >
                    <table
                        style={{
                            width: "100%",
                            borderCollapse: "collapse",
                            fontSize: "14px",
                        }}
                    >
                        <thead>
                            <tr
                                style={{
                                    borderBottom: "1px solid var(--border)",
                                    textAlign: "left",
                                    color: "var(--text-muted)",
                                    fontSize: "12px",
                                    textTransform: "uppercase",
                                    letterSpacing: "0.04em",
                                }}
                            >
                                <th style={{ padding: "12px 16px" }}>Run</th>
                                <th style={{ padding: "12px 16px" }}>Source</th>
                                <th style={{ padding: "12px 16px" }}>Status</th>
                                <th style={{ padding: "12px 16px" }}>Root</th>
                                <th style={{ padding: "12px 16px" }}>
                                    Started
                                </th>
                                <th style={{ padding: "12px 16px" }}>
                                    Scanner
                                </th>
                            </tr>
                        </thead>
                        <tbody>
                            {scans.map((scan) => (
                                <tr
                                    key={scan.id}
                                    style={{
                                        borderBottom: "1px solid var(--border-subtle)",
                                    }}
                                >
                                    <td style={{ padding: "12px 16px" }}>
                                        <a
                                            href={`#/database/scan-runs/${scan.id}`}
                                            style={{
                                                color: "var(--link)",
                                                fontWeight: 600,
                                                textDecoration: "none",
                                            }}
                                        >
                                            #{scan.id}
                                        </a>
                                    </td>
                                    <td style={{ padding: "12px 16px" }}>
                                        {scan.source_name}
                                    </td>
                                    <td style={{ padding: "12px 16px" }}>
                                        {scan.status}
                                    </td>
                                    <td
                                        style={{
                                            padding: "12px 16px",
                                            fontFamily:
                                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                                            fontSize: "12px",
                                            overflowWrap: "anywhere",
                                        }}
                                    >
                                        {scan.scan_root}
                                    </td>
                                    <td style={{ padding: "12px 16px" }}>
                                        {scan.started_at}
                                    </td>
                                    <td style={{ padding: "12px 16px" }}>
                                        {scan.scanner_version}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </section>
    );
}

export default Scans;
