import { useEffect, useState } from "react";

import {
    getInspectorFindingDetail,
    getInspectorFindings,
    type FindingDetailResponse,
    type FindingsListResponse,
    type InspectorDataset,
} from "../../api/inspector";
import {
    BackBar,
    cardStyle,
    EmptyState,
    EntityLink,
    ErrorBanner,
    EventTable,
    formatTimestamp,
    inputStyle,
    JsonBlock,
    monoStyle,
    StatusBadge,
    tableCardStyle,
    tableStyle,
    tdStyle,
    thStyle,
    type NavigateInspectorFn,
} from "./shared";

interface FindingsViewProps {
    dataset: InspectorDataset;
    selectedId?: number;
    initialState?: string;
    onNavigate: NavigateInspectorFn;
}

export function FindingsView({
    dataset,
    selectedId,
    initialState = "",
    onNavigate,
}: FindingsViewProps) {
    if (selectedId !== undefined) {
        return (
            <FindingDetail
                dataset={dataset}
                findingId={selectedId}
                onNavigate={onNavigate}
            />
        );
    }

    return (
        <FindingList
            dataset={dataset}
            initialState={initialState}
            onNavigate={onNavigate}
        />
    );
}

function FindingList({
    dataset,
    initialState,
    onNavigate,
}: {
    dataset: InspectorDataset;
    initialState: string;
    onNavigate: NavigateInspectorFn;
}) {
    const [state, setState] = useState(initialState);
    const [classification, setClassification] = useState("");
    const [search, setSearch] = useState("");
    const [data, setData] = useState<FindingsListResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorFindings({
            dataset,
            state: state || undefined,
            classification: classification || undefined,
            search: search.trim() || undefined,
            limit: 200,
        })
            .then((res) => {
                if (active) {
                    setError(null);
                    setData(res);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load findings.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, state, classification, search]);

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
            <div
                style={{
                    display: "flex",
                    gap: "10px",
                    flexWrap: "wrap",
                    alignItems: "center",
                }}
            >
                <select
                    aria-label="Filter by finding state"
                    value={state}
                    onChange={(e) => setState(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All states</option>
                    <option value="current">current</option>
                    <option value="classified">classified</option>
                    <option value="missing">missing</option>
                </select>

                <select
                    aria-label="Filter by classification"
                    value={classification}
                    onChange={(e) => setClassification(e.target.value)}
                    style={inputStyle}
                >
                    <option value="">All classifications</option>
                    {(data?.available_classifications ?? []).map((cls) => (
                        <option key={cls} value={cls}>
                            {cls}
                        </option>
                    ))}
                </select>

                <input
                    type="search"
                    placeholder="Search path, filename, classification, or Finding ID…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    style={{ ...inputStyle, minWidth: "260px", flex: "1 1 260px" }}
                />

                {data && (
                    <span style={{ fontSize: "13px", color: "var(--text-muted)" }}>
                        {data.total.toLocaleString()} finding(s)
                    </span>
                )}
            </div>

            {error && <ErrorBanner message={error} />}
            {!error && !data && (
                <p style={{ color: "var(--text-muted)" }}>Loading findings…</p>
            )}
            {!error && data && data.findings.length === 0 && (
                <EmptyState message="No Findings match the current filter." />
            )}

            {!error && data && data.findings.length > 0 && (
                <div style={tableCardStyle}>
                    <table style={tableStyle}>
                        <thead>
                            <tr>
                                <th style={thStyle}>Finding</th>
                                <th style={thStyle}>State</th>
                                <th style={thStyle}>Classification</th>
                                <th style={thStyle}>Path</th>
                                <th style={thStyle}>Discovery Run</th>
                                <th style={thStyle}>Promoted File</th>
                            </tr>
                        </thead>
                        <tbody>
                            {data.findings.map((fn) => (
                                <tr key={fn.id} className="bilder-table-row">
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Finding #${fn.id}`}
                                            tone="amber"
                                            onClick={() =>
                                                onNavigate("findings", fn.id)
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        <StatusBadge value={fn.state} />
                                    </td>
                                    <td style={tdStyle}>
                                        {fn.classification ? (
                                            <code style={monoStyle}>
                                                {fn.classification}
                                            </code>
                                        ) : (
                                            "—"
                                        )}
                                    </td>
                                    <td
                                        style={{
                                            ...tdStyle,
                                            ...monoStyle,
                                            overflowWrap: "anywhere",
                                        }}
                                    >
                                        {fn.rel_path}
                                    </td>
                                    <td style={tdStyle}>
                                        <EntityLink
                                            label={`Run #${fn.scan_run_id}`}
                                            tone="slate"
                                            onClick={() =>
                                                onNavigate(
                                                    "scan-runs",
                                                    fn.scan_run_id,
                                                )
                                            }
                                        />
                                    </td>
                                    <td style={tdStyle}>
                                        {fn.classified_file_id !== null ? (
                                            <div
                                                style={{
                                                    display: "flex",
                                                    alignItems: "center",
                                                    gap: "6px",
                                                    flexWrap: "wrap",
                                                }}
                                            >
                                                <EntityLink
                                                    label={`File #${fn.classified_file_id}`}
                                                    tone="slate"
                                                    onClick={() =>
                                                        onNavigate(
                                                            "files",
                                                            fn.classified_file_id!,
                                                        )
                                                    }
                                                />
                                                {fn.classified_photo_id !== null && (
                                                    <EntityLink
                                                        label={`Photo #${fn.classified_photo_id}`}
                                                        onClick={() =>
                                                            onNavigate(
                                                                "photos",
                                                                fn.classified_photo_id!,
                                                            )
                                                        }
                                                    />
                                                )}
                                            </div>
                                        ) : (
                                            <span
                                                style={{
                                                    color: "#94a3b8",
                                                    fontSize: "12.5px",
                                                }}
                                            >
                                                Not promoted
                                            </span>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}

function FindingDetail({
    dataset,
    findingId,
    onNavigate,
}: {
    dataset: InspectorDataset;
    findingId: number;
    onNavigate: NavigateInspectorFn;
}) {
    const [data, setData] = useState<FindingDetailResponse | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getInspectorFindingDetail(findingId, dataset)
            .then((res) => {
                if (active) {
                    setError(null);
                    setData(res);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : `Could not load Finding #${findingId}.`,
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [dataset, findingId]);

    if (error) {
        return (
            <div>
                <BackBar
                    label="Back to Findings"
                    onBack={() => onNavigate("findings")}
                />
                <ErrorBanner message={error} />
            </div>
        );
    }

    if (!data) {
        return <p style={{ color: "var(--text-muted)" }}>Loading Finding #{findingId}…</p>;
    }

    const { finding, promoted_file, events } = data;

    return (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
            <BackBar
                label="Back to Findings"
                onBack={() => onNavigate("findings")}
                right={<StatusBadge value={finding.state} />}
            />

            <section style={cardStyle}>
                <h2 style={{ margin: "0 0 14px", fontSize: "20px" }}>
                    Finding #{finding.id}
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
                    <dt style={{ color: "var(--text-muted)" }}>Relative Path</dt>
                    <dd style={{ margin: 0, ...monoStyle, overflowWrap: "anywhere" }}>
                        {finding.rel_path}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Filename</dt>
                    <dd style={{ margin: 0, ...monoStyle }}>{finding.filename}</dd>

                    <dt style={{ color: "var(--text-muted)" }}>Classification</dt>
                    <dd style={{ margin: 0 }}>
                        {finding.classification ? (
                            <code style={monoStyle}>{finding.classification}</code>
                        ) : (
                            "—"
                        )}
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Scan Root</dt>
                    <dd style={{ margin: 0 }}>
                        <EntityLink
                            label={
                                finding.scan_root_label ??
                                `Root #${finding.scan_root_id}`
                            }
                            tone="slate"
                            onClick={() =>
                                onNavigate("scan-roots", finding.scan_root_id)
                            }
                        />
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Discovery ScanRun</dt>
                    <dd
                        style={{
                            margin: 0,
                            display: "flex",
                            alignItems: "center",
                            gap: "8px",
                        }}
                    >
                        <EntityLink
                            label={`Run #${finding.scan_run_id}`}
                            tone="slate"
                            onClick={() =>
                                onNavigate("scan-runs", finding.scan_run_id)
                            }
                        />
                        <StatusBadge value={finding.scan_run_status} />
                    </dd>

                    <dt style={{ color: "var(--text-muted)" }}>Discovered At</dt>
                    <dd style={{ margin: 0 }}>
                        {formatTimestamp(finding.discovered_at)}
                    </dd>
                </dl>
            </section>

            {promoted_file && (
                <section
                    style={{
                        ...cardStyle,
                        background: "var(--accent-soft)",
                        borderColor: "var(--accent-border)",
                    }}
                >
                    <h3 style={{ margin: "0 0 10px", fontSize: "15.5px", color: "var(--link)" }}>
                        Promoted to Cataloged File (Provenance Retained)
                    </h3>
                    <div
                        style={{
                            display: "flex",
                            alignItems: "center",
                            gap: "10px",
                            flexWrap: "wrap",
                            fontSize: "13.5px",
                        }}
                    >
                        <EntityLink
                            label={`File #${promoted_file.id}`}
                            tone="slate"
                            onClick={() => onNavigate("files", promoted_file.id)}
                        />
                        <StatusBadge value={promoted_file.state} />
                        <EntityLink
                            label={`Photo #${promoted_file.photo_id}`}
                            onClick={() =>
                                onNavigate("photos", promoted_file.photo_id)
                            }
                        />
                        <StatusBadge value={promoted_file.photo_status} />
                        <code style={monoStyle}>{promoted_file.rel_path}</code>
                    </div>
                </section>
            )}

            <section style={cardStyle}>
                <h3 style={{ margin: "0 0 10px", fontSize: "15.5px" }}>
                    Recorded Evidence
                </h3>
                <JsonBlock data={finding.evidence} emptyLabel="No structured evidence recorded." />
            </section>

            <section>
                <h3 style={{ margin: "0 0 10px", fontSize: "16px" }}>
                    Audit Events ({events.length})
                </h3>
                <EventTable events={events} onNavigate={onNavigate} />
            </section>
        </div>
    );
}
