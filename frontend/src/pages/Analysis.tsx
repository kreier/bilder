import { useCallback, useEffect, useRef, useState } from "react";

import {
    cancelAnalysisJob,
    decideAnalysisProposal,
    findSimilarPhotos,
    getAnalysisClusters,
    getAnalysisJobStatus,
    getAnalysisProposals,
    getAnalysisSummary,
    startAnalysisJob,
    type AnalysisCluster,
    type AnalysisJobStatus,
    type AnalysisPhotoBrief,
    type AnalysisProposal,
    type AnalysisSummary,
    type SimilarPhotosResponse,
} from "../api/analysis";
import { FORCE_WASM } from "../api/client";
import { getPhotoPreviewUrl } from "../api/collections";

type TabId = "proposals" | "clusters" | "similar";

const PROPOSAL_TYPE_LABELS: Record<string, string> = {
    visual_duplicate: "Visual Similarity",
    metadata_date_from_filename: "Filename Date",
    metadata_conflict_resolution: "Metadata Conflict",
    collection_suggestion: "Album Suggestion",
    person_tag_suggestion: "Person Suggestion",
};

const CLUSTER_TYPE_LABELS: Record<string, string> = {
    visual_similarity: "Visual Similarity",
    burst: "Burst Sequence",
    event: "Event Cluster",
};

function PhotoThumb({
    photo,
    size = 180,
    onInspectSimilar,
}: {
    photo: AnalysisPhotoBrief | null;
    size?: number;
    onInspectSimilar?: (photoId: number) => void;
}) {
    if (!photo) {
        return (
            <div
                style={{
                    width: size,
                    height: size,
                    borderRadius: "8px",
                    background: "#f1f5f9",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    fontSize: "12px",
                    color: "#94a3b8",
                    flexShrink: 0,
                }}
            >
                No file
            </div>
        );
    }

    const previewPreset = size >= 240 ? "medium" : "thumb";
    const relPath = photo.primary_rel_path ?? photo.primary_filename ?? "—";
    const dims =
        photo.width && photo.height ? `${photo.width}×${photo.height}` : null;
    const dateStr = photo.captured_at ? photo.captured_at.slice(0, 10) : null;

    return (
        <div
            style={{
                width: size,
                flexShrink: 0,
                display: "flex",
                flexDirection: "column",
                gap: "5px",
            }}
        >
            <div
                style={{
                    width: size,
                    height: Math.round(size * 0.78),
                    borderRadius: "8px",
                    overflow: "hidden",
                    background: "#0f172a",
                    border: "1px solid #cbd5e1",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    position: "relative",
                }}
            >
                {photo.previewable ? (
                    <img
                        src={getPhotoPreviewUrl(photo.id, previewPreset)}
                        alt={photo.primary_filename ?? `Photo #${photo.id}`}
                        loading="lazy"
                        decoding="async"
                        style={{
                            width: "100%",
                            height: "100%",
                            objectFit: "cover",
                        }}
                    />
                ) : (
                    <span
                        style={{
                            fontSize: "12px",
                            color: "#e2e8f0",
                            fontWeight: 600,
                        }}
                    >
                        #{photo.id}
                    </span>
                )}
                <span
                    style={{
                        position: "absolute",
                        top: "6px",
                        left: "6px",
                        padding: "2px 6px",
                        borderRadius: "5px",
                        background: "rgba(15, 23, 42, 0.75)",
                        color: "#f8fafc",
                        fontSize: "11px",
                        fontWeight: 600,
                        fontFamily:
                            "ui-monospace, SFMono-Regular, Menlo, monospace",
                    }}
                >
                    #{photo.id}
                </span>
            </div>
            <div
                style={{
                    fontSize: "12px",
                    lineHeight: 1.35,
                    color: "#0f172a",
                    fontWeight: 600,
                    fontFamily:
                        "ui-monospace, SFMono-Regular, Menlo, monospace",
                    overflowWrap: "anywhere",
                }}
                title={relPath}
            >
                {relPath}
            </div>
            {(dims || dateStr) && (
                <div style={{ fontSize: "11.5px", color: "#64748b" }}>
                    {[dims, dateStr].filter(Boolean).join(" · ")}
                </div>
            )}
            {onInspectSimilar && (
                <button
                    type="button"
                    onClick={() => onInspectSimilar(photo.id)}
                    style={{
                        border: "1px solid #cbd5e1",
                        background: "#ffffff",
                        color: "#2563eb",
                        borderRadius: "5px",
                        padding: "3px 8px",
                        fontSize: "11.5px",
                        fontWeight: 600,
                        cursor: "pointer",
                        alignSelf: "flex-start",
                    }}
                >
                    Find similar
                </button>
            )}
        </div>
    );
}

function Analysis() {
    const [tab, setTab] = useState<TabId>("proposals");
    const [summary, setSummary] = useState<AnalysisSummary | null>(null);
    const [job, setJob] = useState<AnalysisJobStatus | null>(null);
    const [proposals, setProposals] = useState<AnalysisProposal[]>([]);
    const [proposalsTotal, setProposalsTotal] = useState(0);
    const [clusters, setClusters] = useState<AnalysisCluster[]>([]);
    const [clustersTotal, setClustersTotal] = useState(0);

    const [statusFilter, setStatusFilter] = useState("pending");
    const [typeFilter, setTypeFilter] = useState("");
    const [clusterTypeFilter, setClusterTypeFilter] = useState("");
    const [thumbSize, setThumbSize] = useState<number>(180);
    const [maxHamming, setMaxHamming] = useState(10);
    const [recompute, setRecompute] = useState(false);

    const [selectedChoices, setSelectedChoices] = useState<
        Record<number, string>
    >({});
    const [busyProposalId, setBusyProposalId] = useState<number | null>(null);
    const [feedback, setFeedback] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);

    // Similar photo lookup tab state
    const [similarInput, setSimilarInput] = useState("");
    const [similarDistance, setSimilarDistance] = useState(16);
    const [similarResult, setSimilarResult] =
        useState<SimilarPhotosResponse | null>(null);
    const [similarLoading, setSimilarLoading] = useState(false);

    const prevJobStatusRef = useRef<string | null>(null);

    const loadAll = useCallback(async () => {
        try {
            const [sumData, jobData, propData, clData] = await Promise.all([
                getAnalysisSummary(),
                getAnalysisJobStatus(),
                getAnalysisProposals({
                    status: statusFilter || undefined,
                    proposal_type: typeFilter || undefined,
                    limit: 50,
                }),
                getAnalysisClusters({
                    cluster_type: clusterTypeFilter || undefined,
                    limit: 40,
                }),
            ]);
            setSummary(sumData);
            setJob(jobData);
            setProposals(propData.proposals);
            setProposalsTotal(propData.total);
            setClusters(clData.clusters);
            setClustersTotal(clData.total);
            setError(null);
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Failed to load analysis state.",
            );
        }
    }, [statusFilter, typeFilter, clusterTypeFilter]);

    useEffect(() => {
        const timer = window.setTimeout(() => {
            void loadAll();
        }, 0);
        return () => window.clearTimeout(timer);
    }, [loadAll]);

    // Poll running analysis job
    useEffect(() => {
        if (job?.status !== "running") {
            return;
        }
        const timer = window.setInterval(() => {
            getAnalysisJobStatus()
                .then(setJob)
                .catch(() => {
                    // Keep polling through transient reload hiccups.
                });
        }, 700);
        return () => window.clearInterval(timer);
    }, [job?.status]);

    // Reload summary, proposals, and clusters right when a background analysis finishes
    useEffect(() => {
        const currentStatus = job?.status ?? null;
        if (
            prevJobStatusRef.current === "running" &&
            currentStatus === "completed"
        ) {
            const timer = window.setTimeout(() => {
                void loadAll();
            }, 0);
            prevJobStatusRef.current = currentStatus;
            return () => window.clearTimeout(timer);
        }
        prevJobStatusRef.current = currentStatus;
    }, [job?.status, loadAll]);

    const handleRunAnalysis = async () => {
        setError(null);
        setFeedback(null);
        try {
            const started = await startAnalysisJob({
                max_hamming: maxHamming,
                recompute_signatures: recompute,
            });
            setJob(started);
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not start analysis.",
            );
        }
    };

    const handleCancelAnalysis = async () => {
        try {
            const updated = await cancelAnalysisJob();
            setJob(updated);
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not cancel analysis job.",
            );
        }
    };

    const handleDecide = async (
        proposal: AnalysisProposal,
        action: "accept" | "dismiss",
    ) => {
        setBusyProposalId(proposal.id);
        setError(null);
        setFeedback(null);
        try {
            const chosen = selectedChoices[proposal.id];
            const res = await decideAnalysisProposal(
                proposal.id,
                action,
                action === "accept" ? chosen : undefined,
            );
            setFeedback(
                action === "accept"
                    ? `Accepted proposal #${proposal.id} (${res.status}).`
                    : `Dismissed proposal #${proposal.id}. Future runs will not re-propose it.`,
            );
            await loadAll();
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not update proposal.",
            );
        } finally {
            setBusyProposalId(null);
        }
    };

    const runSimilarLookup = async (photoId: number) => {
        setTab("similar");
        setSimilarInput(String(photoId));
        setSimilarLoading(true);
        setError(null);
        try {
            const res = await findSimilarPhotos(photoId, similarDistance);
            setSimilarResult(res);
        } catch (err: unknown) {
            setSimilarResult(null);
            setError(
                err instanceof Error
                    ? err.message
                    : "Could not find similar photos.",
            );
        } finally {
            setSimilarLoading(false);
        }
    };

    const isRunning = job?.status === "running";

    return (
        <div style={{ maxWidth: "1180px" }}>
            <header
                style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    gap: "16px",
                    flexWrap: "wrap",
                    marginBottom: "22px",
                }}
            >
                <div>
                    <h1
                        style={{
                            margin: 0,
                            fontSize: "28px",
                            fontWeight: 700,
                            letterSpacing: "-0.02em",
                        }}
                    >
                        Advanced Analysis &amp; Proposals
                    </h1>
                    <p
                        style={{
                            margin: "6px 0 0",
                            color: "#475569",
                            fontSize: "14px",
                        }}
                    >
                        Perceptual hashing (pHash/dHash), visual &amp; event
                        clustering, and non-authoritative proposals.{" "}
                        <strong>
                            Analysis can propose; the catalogue remains
                            authoritative.
                        </strong>
                    </p>
                </div>

                {!FORCE_WASM && (
                    <div
                        style={{
                            display: "flex",
                            alignItems: "center",
                            gap: "10px",
                            flexWrap: "wrap",
                        }}
                    >
                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "6px",
                                fontSize: "13px",
                                color: "#334155",
                            }}
                        >
                            <span>Max Hamming</span>
                            <select
                                value={maxHamming}
                                onChange={(e) =>
                                    setMaxHamming(Number(e.target.value))
                                }
                                disabled={isRunning}
                                style={{
                                    padding: "6px 8px",
                                    borderRadius: "6px",
                                    border: "1px solid #cbd5e1",
                                    background: "#ffffff",
                                }}
                            >
                                <option value={6}>6 (strict)</option>
                                <option value={10}>10 (balanced)</option>
                                <option value={14}>14 (broad)</option>
                            </select>
                        </label>

                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "6px",
                                fontSize: "13px",
                                color: "#334155",
                            }}
                        >
                            <input
                                type="checkbox"
                                checked={recompute}
                                onChange={(e) => setRecompute(e.target.checked)}
                                disabled={isRunning}
                            />
                            <span>Recompute hashes</span>
                        </label>

                        <button
                            type="button"
                            onClick={() => void handleRunAnalysis()}
                            disabled={isRunning}
                            style={{
                                padding: "9px 16px",
                                borderRadius: "8px",
                                border: "none",
                                background: isRunning ? "#94a3b8" : "#2563eb",
                                color: "#ffffff",
                                fontWeight: 600,
                                fontSize: "13px",
                                cursor: isRunning ? "not-allowed" : "pointer",
                            }}
                        >
                            {isRunning ? "Analyzing…" : "Run Analysis"}
                        </button>
                    </div>
                )}
            </header>

            {FORCE_WASM && (
                <div
                    style={{
                        padding: "14px 18px",
                        borderRadius: "10px",
                        background: "#f8fafc",
                        border: "1px solid #cbd5e1",
                        color: "#334155",
                        fontSize: "14px",
                        marginBottom: "20px",
                    }}
                >
                    Perceptual analysis requires the self-hosted Bilder
                    backend with read-only access to the photo archive.
                </div>
            )}

            {summary && !summary.pillow_available && !FORCE_WASM && (
                <div
                    style={{
                        padding: "12px 16px",
                        borderRadius: "10px",
                        background: "#fefce8",
                        border: "1px solid #fde047",
                        color: "#854d0e",
                        fontSize: "13px",
                        marginBottom: "18px",
                    }}
                >
                    <strong>Note:</strong> Running with the pure-Python stdlib
                    decoder (PNG/BMP only). Install <code>pillow</code> in your
                    Python environment (or run via Docker) to compute perceptual
                    hashes for JPEG/WebP/TIFF photos.
                </div>
            )}

            {/* Background Analysis Progress Banner */}
            {job && job.status !== "idle" && (
                <section
                    style={{
                        padding: "14px 18px",
                        borderRadius: "10px",
                        marginBottom: "18px",
                        border:
                            job.status === "completed"
                                ? "1px solid #a8dab5"
                                : job.status === "failed"
                                  ? "1px solid #f28b82"
                                  : "1px solid #aecbfa",
                        background:
                            job.status === "completed"
                                ? "#e6f4ea"
                                : job.status === "failed"
                                  ? "#fce8e6"
                                  : "#e8f0fe",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "12px",
                        flexWrap: "wrap",
                        fontSize: "13px",
                    }}
                >
                    <div>
                        <strong>
                            {job.status === "running"
                                ? job.phase_detail || "Running analysis…"
                                : job.status === "completed"
                                  ? "Analysis completed"
                                  : job.status === "cancelled"
                                    ? "Analysis cancelled"
                                    : "Analysis failed"}
                        </strong>
                        <div style={{ marginTop: "4px", color: "#334155" }}>
                            {job.status === "running" && (
                                <>
                                    {job.photos_processed.toLocaleString()} /{" "}
                                    {job.total_photos.toLocaleString()} photos
                                    {job.current_photo
                                        ? ` · ${job.current_photo}`
                                        : ""}
                                </>
                            )}
                            {job.status === "completed" && job.result && (
                                <>
                                    {Number(
                                        job.result.fingerprinted_new ?? 0,
                                    ).toLocaleString()}{" "}
                                    newly hashed (
                                    {Number(
                                        job.result.fingerprinted_skipped ?? 0,
                                    ).toLocaleString()}{" "}
                                    cached) ·{" "}
                                    {Number(
                                        job.result.visual_clusters ?? 0,
                                    ).toLocaleString()}{" "}
                                    visual clusters ·{" "}
                                    {Number(
                                        job.result.proposals_created ?? 0,
                                    ).toLocaleString()}{" "}
                                    new proposals
                                </>
                            )}
                            {job.error && <span>{job.error}</span>}
                        </div>
                    </div>

                    {isRunning && (
                        <button
                            type="button"
                            onClick={() => void handleCancelAnalysis()}
                            style={{
                                padding: "6px 12px",
                                borderRadius: "6px",
                                border: "1px solid #cbd5e1",
                                background: "#ffffff",
                                color: "#0f172a",
                                fontWeight: 600,
                                cursor: "pointer",
                            }}
                        >
                            Cancel
                        </button>
                    )}
                </section>
            )}

            {error && (
                <div
                    style={{
                        padding: "12px 16px",
                        borderRadius: "8px",
                        background: "#fef2f2",
                        border: "1px solid #fecaca",
                        color: "#991b1b",
                        fontSize: "13px",
                        marginBottom: "16px",
                    }}
                >
                    {error}
                </div>
            )}

            {feedback && (
                <div
                    style={{
                        padding: "12px 16px",
                        borderRadius: "8px",
                        background: "#ecfdf5",
                        border: "1px solid #a7f3d0",
                        color: "#065f46",
                        fontSize: "13px",
                        marginBottom: "16px",
                    }}
                >
                    {feedback}
                </div>
            )}

            {/* KPI Cards */}
            {summary && (
                <div
                    style={{
                        display: "grid",
                        gridTemplateColumns:
                            "repeat(auto-fit, minmax(200px, 1fr))",
                        gap: "14px",
                        marginBottom: "22px",
                    }}
                >
                    <KpiCard
                        label="Perceptual Fingerprints"
                        value={`${summary.fingerprinted_photos.toLocaleString()} / ${summary.total_active_photos.toLocaleString()}`}
                        sub={`${summary.coverage_percent}% coverage · decoder: ${summary.decoder}`}
                    />
                    <KpiCard
                        label="Pending Proposals"
                        value={(
                            summary.proposals.by_status.pending ?? 0
                        ).toLocaleString()}
                        sub={`${summary.proposals.by_status.accepted ?? 0} accepted · ${summary.proposals.by_status.dismissed ?? 0} dismissed`}
                    />
                    <KpiCard
                        label="Visual Similarity Groups"
                        value={(
                            summary.clusters.by_type.visual_similarity ?? 0
                        ).toLocaleString()}
                        sub="Near-duplicates & variants"
                    />
                    <KpiCard
                        label="Bursts & Events"
                        value={(
                            (summary.clusters.by_type.burst ?? 0) +
                            (summary.clusters.by_type.event ?? 0)
                        ).toLocaleString()}
                        sub={`${summary.clusters.by_type.burst ?? 0} bursts · ${summary.clusters.by_type.event ?? 0} events`}
                    />
                </div>
            )}

            {/* Tabs */}
            <div
                style={{
                    display: "flex",
                    gap: "8px",
                    borderBottom: "1px solid #e2e8f0",
                    marginBottom: "18px",
                }}
            >
                {(
                    [
                        {
                            id: "proposals",
                            label: `Proposals (${proposalsTotal})`,
                        },
                        {
                            id: "clusters",
                            label: `Clusters (${clustersTotal})`,
                        },
                        {
                            id: "similar",
                            label: "Find Visually Similar",
                        },
                    ] as const
                ).map((t) => {
                    const active = tab === t.id;
                    return (
                        <button
                            key={t.id}
                            type="button"
                            onClick={() => setTab(t.id)}
                            style={{
                                padding: "10px 16px",
                                border: "none",
                                borderBottom: active
                                    ? "2px solid #2563eb"
                                    : "2px solid transparent",
                                background: "transparent",
                                color: active ? "#2563eb" : "#475569",
                                fontWeight: active ? 700 : 500,
                                fontSize: "14px",
                                cursor: "pointer",
                            }}
                        >
                            {t.label}
                        </button>
                    );
                })}
            </div>

            {/* Tab 1: Proposals Queue */}
            {tab === "proposals" && (
                <div>
                    <div
                        style={{
                            display: "flex",
                            gap: "10px",
                            flexWrap: "wrap",
                            alignItems: "center",
                            marginBottom: "16px",
                        }}
                    >
                        <select
                            value={statusFilter}
                            onChange={(e) => setStatusFilter(e.target.value)}
                            style={selectStyle}
                        >
                            <option value="pending">Pending Review</option>
                            <option value="accepted">Accepted</option>
                            <option value="dismissed">Dismissed</option>
                            <option value="">All Statuses</option>
                        </select>

                        <select
                            value={typeFilter}
                            onChange={(e) => setTypeFilter(e.target.value)}
                            style={selectStyle}
                        >
                            <option value="">All Proposal Types</option>
                            {Object.entries(PROPOSAL_TYPE_LABELS).map(
                                ([key, label]) => (
                                    <option key={key} value={key}>
                                        {label}
                                    </option>
                                ),
                            )}
                        </select>

                        <select
                            aria-label="Thumbnail preview size"
                            value={thumbSize}
                            onChange={(e) =>
                                setThumbSize(Number(e.target.value))
                            }
                            style={selectStyle}
                        >
                            <option value={120}>Preview: Small (120px)</option>
                            <option value={180}>Preview: Medium (180px)</option>
                            <option value={280}>Preview: Large (280px)</option>
                        </select>

                        <span
                            style={{
                                fontSize: "12.5px",
                                color: "#475569",
                                background: "#f8fafc",
                                border: "1px solid #e2e8f0",
                                borderRadius: "8px",
                                padding: "6px 10px",
                                flex: "1 1 280px",
                            }}
                        >
                            <strong>Note:</strong> Accepting a Visual Similarity
                            match records a non-destructive{" "}
                            <code>visual_variant</code> link in{" "}
                            <code>photo_derivation</code> without modifying or
                            deleting files on disk.
                        </span>
                    </div>

                    {proposals.length === 0 ? (
                        <div style={emptyCardStyle}>
                            No proposals match the current filter. Click{" "}
                            <strong>Run Analysis</strong> to compute perceptual
                            hashes and generate reviewable suggestions.
                        </div>
                    ) : (
                        <div
                            style={{
                                display: "flex",
                                flexDirection: "column",
                                gap: "12px",
                            }}
                        >
                            {proposals.map((prop) => {
                                const options = Array.isArray(
                                    prop.payload.options,
                                )
                                    ? (prop.payload.options as Array<{
                                          source_type: string;
                                          value: string;
                                      }>)
                                    : null;
                                const chosenVal =
                                    selectedChoices[prop.id] ??
                                    (typeof prop.payload.proposed_value ===
                                    "string"
                                        ? prop.payload.proposed_value
                                        : "");

                                return (
                                    <div
                                        key={prop.id}
                                        style={{
                                            background: "#ffffff",
                                            border: "1px solid #e2e8f0",
                                            borderRadius: "12px",
                                            padding: "16px 18px",
                                            display: "flex",
                                            justifyContent: "space-between",
                                            gap: "16px",
                                            flexWrap: "wrap",
                                        }}
                                    >
                                        <div
                                            style={{
                                                display: "flex",
                                                gap: "16px",
                                                flex: 1,
                                                minWidth: "280px",
                                                flexWrap: "wrap",
                                            }}
                                        >
                                            <PhotoThumb
                                                photo={prop.photo}
                                                size={thumbSize}
                                                onInspectSimilar={(id) =>
                                                    void runSimilarLookup(id)
                                                }
                                            />
                                            {prop.related_photo && (
                                                <PhotoThumb
                                                    photo={prop.related_photo}
                                                    size={thumbSize}
                                                    onInspectSimilar={(id) =>
                                                        void runSimilarLookup(
                                                            id,
                                                        )
                                                    }
                                                />
                                            )}

                                            <div style={{ flex: "1 1 220px" }}>
                                                <div
                                                    style={{
                                                        display: "flex",
                                                        gap: "8px",
                                                        alignItems: "center",
                                                        flexWrap: "wrap",
                                                        marginBottom: "6px",
                                                    }}
                                                >
                                                    <span style={badgeStyle}>
                                                        {PROPOSAL_TYPE_LABELS[
                                                            prop.proposal_type
                                                        ] ?? prop.proposal_type}
                                                    </span>
                                                    <span
                                                        style={{
                                                            fontSize: "12px",
                                                            color: "#64748b",
                                                            fontWeight: 600,
                                                        }}
                                                    >
                                                        {Math.round(
                                                            prop.confidence *
                                                                100,
                                                        )}
                                                        % confidence
                                                    </span>
                                                    <span
                                                        style={{
                                                            fontSize: "12px",
                                                            color:
                                                                prop.status ===
                                                                "accepted"
                                                                    ? "#15803d"
                                                                    : prop.status ===
                                                                        "dismissed"
                                                                      ? "#64748b"
                                                                      : "#b45309",
                                                            fontWeight: 600,
                                                            textTransform:
                                                                "capitalize",
                                                        }}
                                                    >
                                                        · {prop.status}
                                                    </span>
                                                </div>

                                                <div
                                                    style={{
                                                        fontWeight: 700,
                                                        fontSize: "15px",
                                                        color: "#0f172a",
                                                    }}
                                                >
                                                    {prop.title}
                                                </div>
                                                {prop.proposal_type ===
                                                "visual_duplicate" ? (
                                                    <div
                                                        style={{
                                                            marginTop: "6px",
                                                            fontSize: "12.5px",
                                                            color: "#475569",
                                                            fontFamily:
                                                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                                                        }}
                                                    >
                                                        pHash d=
                                                        {String(
                                                            prop.payload
                                                                .phash_distance ??
                                                                "?",
                                                        )}
                                                        /64 · dHash d=
                                                        {String(
                                                            prop.payload
                                                                .dhash_distance ??
                                                                "?",
                                                        )}
                                                        /64
                                                    </div>
                                                ) : (
                                                    <p
                                                        style={{
                                                            margin: "6px 0 0",
                                                            fontSize: "13px",
                                                            color: "#475569",
                                                            lineHeight: 1.5,
                                                        }}
                                                    >
                                                        {prop.reason}
                                                    </p>
                                                )}

                                                {options &&
                                                    prop.status ===
                                                        "pending" && (
                                                        <div
                                                            style={{
                                                                marginTop:
                                                                    "10px",
                                                                display: "flex",
                                                                gap: "8px",
                                                                alignItems:
                                                                    "center",
                                                                flexWrap:
                                                                    "wrap",
                                                            }}
                                                        >
                                                            <span
                                                                style={{
                                                                    fontSize:
                                                                        "12px",
                                                                    fontWeight: 600,
                                                                    color: "#334155",
                                                                }}
                                                            >
                                                                Choose value:
                                                            </span>
                                                            <select
                                                                value={
                                                                    chosenVal
                                                                }
                                                                onChange={(e) =>
                                                                    setSelectedChoices(
                                                                        (
                                                                            prev,
                                                                        ) => ({
                                                                            ...prev,
                                                                            [prop.id]:
                                                                                e
                                                                                    .target
                                                                                    .value,
                                                                        }),
                                                                    )
                                                                }
                                                                style={
                                                                    selectStyle
                                                                }
                                                            >
                                                                {options.map(
                                                                    (opt) => (
                                                                        <option
                                                                            key={`${opt.source_type}-${opt.value}`}
                                                                            value={
                                                                                opt.value
                                                                            }
                                                                        >
                                                                            {
                                                                                opt.source_type
                                                                            }
                                                                            :{" "}
                                                                            {
                                                                                opt.value
                                                                            }
                                                                        </option>
                                                                    ),
                                                                )}
                                                            </select>
                                                        </div>
                                                    )}
                                            </div>
                                        </div>

                                        {prop.status === "pending" && (
                                            <div
                                                style={{
                                                    display: "flex",
                                                    flexDirection: "column",
                                                    gap: "8px",
                                                    justifyContent: "center",
                                                    minWidth: "120px",
                                                }}
                                            >
                                                <button
                                                    type="button"
                                                    disabled={
                                                        busyProposalId ===
                                                        prop.id
                                                    }
                                                    onClick={() =>
                                                        void handleDecide(
                                                            prop,
                                                            "accept",
                                                        )
                                                    }
                                                    style={{
                                                        padding: "8px 14px",
                                                        borderRadius: "8px",
                                                        border: "none",
                                                        background: "#16a34a",
                                                        color: "#ffffff",
                                                        fontWeight: 600,
                                                        fontSize: "13px",
                                                        cursor: "pointer",
                                                    }}
                                                >
                                                    Accept
                                                </button>
                                                <button
                                                    type="button"
                                                    disabled={
                                                        busyProposalId ===
                                                        prop.id
                                                    }
                                                    onClick={() =>
                                                        void handleDecide(
                                                            prop,
                                                            "dismiss",
                                                        )
                                                    }
                                                    style={{
                                                        padding: "8px 14px",
                                                        borderRadius: "8px",
                                                        border: "1px solid #cbd5e1",
                                                        background: "#ffffff",
                                                        color: "#475569",
                                                        fontWeight: 600,
                                                        fontSize: "13px",
                                                        cursor: "pointer",
                                                    }}
                                                >
                                                    Dismiss
                                                </button>
                                            </div>
                                        )}
                                    </div>
                                );
                            })}
                        </div>
                    )}
                </div>
            )}

            {/* Tab 2: Clusters */}
            {tab === "clusters" && (
                <div>
                    <div
                        style={{
                            display: "flex",
                            gap: "10px",
                            flexWrap: "wrap",
                            marginBottom: "16px",
                        }}
                    >
                        <select
                            value={clusterTypeFilter}
                            onChange={(e) =>
                                setClusterTypeFilter(e.target.value)
                            }
                            style={selectStyle}
                        >
                            <option value="">All Cluster Types</option>
                            {Object.entries(CLUSTER_TYPE_LABELS).map(
                                ([key, label]) => (
                                    <option key={key} value={key}>
                                        {label}
                                    </option>
                                ),
                            )}
                        </select>
                        <select
                            aria-label="Cluster thumbnail preview size"
                            value={thumbSize}
                            onChange={(e) =>
                                setThumbSize(Number(e.target.value))
                            }
                            style={selectStyle}
                        >
                            <option value={120}>Preview: Small (120px)</option>
                            <option value={180}>Preview: Medium (180px)</option>
                            <option value={280}>Preview: Large (280px)</option>
                        </select>
                    </div>

                    {clusters.length === 0 ? (
                        <div style={emptyCardStyle}>
                            No visual similarity, burst, or event clusters
                            detected yet. Run analysis after scanning photos.
                        </div>
                    ) : (
                        <div
                            style={{
                                display: "flex",
                                flexDirection: "column",
                                gap: "14px",
                            }}
                        >
                            {clusters.map((cl) => (
                                <div
                                    key={cl.id}
                                    style={{
                                        background: "#ffffff",
                                        border: "1px solid #e2e8f0",
                                        borderRadius: "12px",
                                        padding: "16px 18px",
                                    }}
                                >
                                    <div
                                        style={{
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "10px",
                                            flexWrap: "wrap",
                                            marginBottom: "10px",
                                        }}
                                    >
                                        <span style={badgeStyle}>
                                            {CLUSTER_TYPE_LABELS[
                                                cl.cluster_type
                                            ] ?? cl.cluster_type}
                                        </span>
                                        <strong style={{ fontSize: "15px" }}>
                                            {cl.label}
                                        </strong>
                                        {cl.summary && (
                                            <span
                                                style={{
                                                    fontSize: "13px",
                                                    color: "#64748b",
                                                }}
                                            >
                                                — {cl.summary}
                                            </span>
                                        )}
                                    </div>

                                    <div
                                        style={{
                                            display: "flex",
                                            gap: "12px",
                                            overflowX: "auto",
                                            paddingBottom: "4px",
                                        }}
                                    >
                                        {cl.members.slice(0, 12).map((m) => (
                                            <div
                                                key={m.photo_id}
                                                style={{
                                                    display: "flex",
                                                    flexDirection: "column",
                                                    gap: "4px",
                                                }}
                                            >
                                                <PhotoThumb
                                                    photo={m.photo}
                                                    size={thumbSize}
                                                    onInspectSimilar={(id) =>
                                                        void runSimilarLookup(
                                                            id,
                                                        )
                                                    }
                                                />
                                                {m.similarity !== null && (
                                                    <span
                                                        style={{
                                                            fontSize: "11px",
                                                            color: "#0f766e",
                                                            fontWeight: 600,
                                                        }}
                                                    >
                                                        {Math.round(
                                                            m.similarity * 100,
                                                        )}
                                                        % (d={m.distance ?? 0})
                                                    </span>
                                                )}
                                            </div>
                                        ))}
                                    </div>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            )}

            {/* Tab 3: Visual Similarity Lookup */}
            {tab === "similar" && (
                <div>
                    <form
                        onSubmit={(e) => {
                            e.preventDefault();
                            const parsed = Number(similarInput);
                            if (Number.isInteger(parsed) && parsed > 0) {
                                void runSimilarLookup(parsed);
                            }
                        }}
                        style={{
                            display: "flex",
                            gap: "10px",
                            flexWrap: "wrap",
                            alignItems: "center",
                            marginBottom: "18px",
                        }}
                    >
                        <input
                            type="number"
                            min={1}
                            placeholder="Photo ID (e.g. 1)"
                            value={similarInput}
                            onChange={(e) => setSimilarInput(e.target.value)}
                            style={{
                                padding: "8px 12px",
                                borderRadius: "8px",
                                border: "1px solid #cbd5e1",
                                width: "180px",
                                fontSize: "13px",
                            }}
                        />
                        <select
                            value={similarDistance}
                            onChange={(e) =>
                                setSimilarDistance(Number(e.target.value))
                            }
                            style={selectStyle}
                        >
                            <option value={8}>Max distance 8 (tight)</option>
                            <option value={16}>Max distance 16 (normal)</option>
                            <option value={24}>Max distance 24 (loose)</option>
                        </select>
                        <button
                            type="submit"
                            disabled={similarLoading || !similarInput}
                            style={{
                                padding: "8px 16px",
                                borderRadius: "8px",
                                border: "none",
                                background: "#2563eb",
                                color: "#ffffff",
                                fontWeight: 600,
                                fontSize: "13px",
                                cursor: "pointer",
                            }}
                        >
                            {similarLoading ? "Searching…" : "Find Similar"}
                        </button>
                    </form>

                    {similarResult && (
                        <div
                            style={{
                                background: "#ffffff",
                                border: "1px solid #e2e8f0",
                                borderRadius: "12px",
                                padding: "18px",
                            }}
                        >
                            <div
                                style={{
                                    display: "flex",
                                    gap: "16px",
                                    alignItems: "center",
                                    marginBottom: "18px",
                                    paddingBottom: "14px",
                                    borderBottom: "1px solid #f1f5f9",
                                }}
                            >
                                <PhotoThumb
                                    photo={similarResult.photo}
                                    size={104}
                                />
                                <div>
                                    <div
                                        style={{
                                            fontWeight: 700,
                                            fontSize: "16px",
                                        }}
                                    >
                                        Reference Photo #
                                        {similarResult.photo_id}
                                    </div>
                                    <div
                                        style={{
                                            fontSize: "12px",
                                            color: "#64748b",
                                            fontFamily:
                                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                                            marginTop: "6px",
                                        }}
                                    >
                                        pHash: {similarResult.phash_64} · dHash:{" "}
                                        {similarResult.dhash_64}
                                    </div>
                                    <div
                                        style={{
                                            fontSize: "13px",
                                            color: "#475569",
                                            marginTop: "6px",
                                        }}
                                    >
                                        {similarResult.total_matches} visually
                                        similar match
                                        {similarResult.total_matches === 1
                                            ? ""
                                            : "es"}{" "}
                                        found.
                                    </div>
                                </div>
                            </div>

                            {similarResult.matches.length === 0 ? (
                                <p style={{ color: "#64748b", margin: 0 }}>
                                    No visually similar photos found within
                                    Hamming distance {similarDistance}.
                                </p>
                            ) : (
                                <div
                                    style={{
                                        display: "flex",
                                        gap: "14px",
                                        flexWrap: "wrap",
                                    }}
                                >
                                    {similarResult.matches.map((m) => (
                                        <div
                                            key={m.photo_id}
                                            style={{
                                                border: "1px solid #e2e8f0",
                                                borderRadius: "10px",
                                                padding: "10px",
                                                background: "#f8fafc",
                                                display: "flex",
                                                flexDirection: "column",
                                                gap: "4px",
                                            }}
                                        >
                                            <PhotoThumb
                                                photo={m.photo}
                                                size={thumbSize}
                                                onInspectSimilar={(id) =>
                                                    void runSimilarLookup(id)
                                                }
                                            />
                                            <div
                                                style={{
                                                    fontSize: "11px",
                                                    fontWeight: 600,
                                                    color: "#0f766e",
                                                }}
                                            >
                                                {Math.round(m.similarity * 100)}
                                                % match
                                            </div>
                                            <div
                                                style={{
                                                    fontSize: "11px",
                                                    color: "#64748b",
                                                }}
                                            >
                                                pHash d={m.phash_distance} ·
                                                dHash d={m.dhash_distance}
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}

function KpiCard({
    label,
    value,
    sub,
}: {
    label: string;
    value: string;
    sub: string;
}) {
    return (
        <div
            style={{
                background: "#ffffff",
                border: "1px solid #e2e8f0",
                borderRadius: "12px",
                padding: "16px 18px",
            }}
        >
            <div
                style={{
                    fontSize: "12px",
                    fontWeight: 600,
                    color: "#64748b",
                    textTransform: "uppercase",
                    letterSpacing: "0.04em",
                }}
            >
                {label}
            </div>
            <div
                style={{
                    fontSize: "24px",
                    fontWeight: 700,
                    color: "#0f172a",
                    marginTop: "6px",
                }}
            >
                {value}
            </div>
            <div
                style={{
                    fontSize: "12px",
                    color: "#64748b",
                    marginTop: "4px",
                }}
            >
                {sub}
            </div>
        </div>
    );
}

const selectStyle = {
    padding: "8px 12px",
    borderRadius: "8px",
    border: "1px solid #cbd5e1",
    background: "#ffffff",
    fontSize: "13px",
    color: "#0f172a",
};

const badgeStyle = {
    display: "inline-block",
    padding: "3px 8px",
    borderRadius: "999px",
    background: "#eff6ff",
    color: "#1d4ed8",
    fontSize: "11px",
    fontWeight: 700,
};

const emptyCardStyle = {
    background: "#ffffff",
    border: "1px dashed #cbd5e1",
    borderRadius: "12px",
    padding: "32px 20px",
    textAlign: "center" as const,
    color: "#64748b",
    fontSize: "14px",
};

export default Analysis;
