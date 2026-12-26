import { useCallback, useEffect, useRef, useState } from "react";

import {
    bulkDecideAnalysisProposals,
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
                    background: "var(--bg-muted)",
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
                    border: "1px solid var(--border-strong)",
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
                    color: "var(--text-primary)",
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
                <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                    {[dims, dateStr].filter(Boolean).join(" · ")}
                </div>
            )}
            {onInspectSimilar && (
                <button
                    type="button"
                    onClick={() => onInspectSimilar(photo.id)}
                    style={{
                        border: "1px solid var(--border-strong)",
                        background: "var(--bg-surface)",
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

const PROPOSALS_PAGE_SIZE = 50;
const CLUSTERS_PAGE_SIZE = 30;

function Analysis() {
    const [tab, setTab] = useState<TabId>("proposals");
    const [summary, setSummary] = useState<AnalysisSummary | null>(null);
    const [job, setJob] = useState<AnalysisJobStatus | null>(null);
    const [proposals, setProposals] = useState<AnalysisProposal[]>([]);
    const [proposalsTotal, setProposalsTotal] = useState(0);
    const [proposalsOffset, setProposalsOffset] = useState(0);
    const [proposalPageInput, setProposalPageInput] = useState("1");
    const [clusters, setClusters] = useState<AnalysisCluster[]>([]);
    const [clustersTotal, setClustersTotal] = useState(0);
    const [clustersOffset, setClustersOffset] = useState(0);

    const [statusFilter, setStatusFilter] = useState("pending");
    const [typeFilter, setTypeFilter] = useState("");
    const [clusterTypeFilter, setClusterTypeFilter] = useState("");
    const [thumbSize, setThumbSize] = useState<number>(180);
    const [maxHamming, setMaxHamming] = useState(10);
    const [scopeYear, setScopeYear] = useState("");
    const [scopeFolder, setScopeFolder] = useState("");
    const [workers, setWorkers] = useState(2);
    const [recompute, setRecompute] = useState(false);
    const [warmThumbnails, setWarmThumbnails] = useState(true);

    const [checkedProposalIds, setCheckedProposalIds] = useState<number[]>([]);
    const [bulkBusy, setBulkBusy] = useState(false);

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
                    limit: PROPOSALS_PAGE_SIZE,
                    offset: proposalsOffset,
                }),
                getAnalysisClusters({
                    cluster_type: clusterTypeFilter || undefined,
                    limit: CLUSTERS_PAGE_SIZE,
                    offset: clustersOffset,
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
    }, [
        statusFilter,
        typeFilter,
        clusterTypeFilter,
        proposalsOffset,
        clustersOffset,
    ]);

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
                warm_thumbnails: warmThumbnails,
                year: scopeYear || undefined,
                path_prefix: scopeFolder || undefined,
                workers,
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

    const pendingOnPageIds = proposals
        .filter((p) => p.status === "pending")
        .map((p) => p.id);
    const pendingOnPageSet = new Set(pendingOnPageIds);
    const activeCheckedProposalIds = checkedProposalIds.filter((id) =>
        pendingOnPageSet.has(id),
    );
    const activeCheckedSet = new Set(activeCheckedProposalIds);

    const toggleProposalCheck = (id: number) => {
        setCheckedProposalIds((prev) =>
            prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
        );
    };

    const handleBulkSelected = async (action: "accept" | "dismiss") => {
        if (activeCheckedProposalIds.length === 0) return;
        setBulkBusy(true);
        setError(null);
        setFeedback(null);
        try {
            const res = await bulkDecideAnalysisProposals({
                action,
                proposal_ids: activeCheckedProposalIds,
            });
            setCheckedProposalIds([]);
            setFeedback(
                `${action === "accept" ? "Accepted" : "Dismissed"} ${res.decided_count.toLocaleString()} selected proposal(s).`,
            );
            await loadAll();
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Bulk proposal action failed.",
            );
        } finally {
            setBulkBusy(false);
        }
    };

    const handleAcceptAllExactVisual = async () => {
        const ok = window.confirm(
            "Accept all pending Visual Similarity proposals with pHash distance = 0/64?\n\n" +
                "This records non-destructive visual_variant links in photo_derivation and does NOT modify or delete any files on disk.",
        );
        if (!ok) return;
        setBulkBusy(true);
        setError(null);
        setFeedback(null);
        try {
            const res = await bulkDecideAnalysisProposals({
                action: "accept",
                proposal_type: "visual_duplicate",
                max_phash_distance: 0,
            });
            setCheckedProposalIds([]);
            setFeedback(
                `Accepted ${res.decided_count.toLocaleString()} exact visual match proposal(s) (pHash d=0).`,
            );
            await loadAll();
        } catch (err: unknown) {
            setError(
                err instanceof Error
                    ? err.message
                    : "Bulk exact-match accept failed.",
            );
        } finally {
            setBulkBusy(false);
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
                            color: "var(--text-secondary)",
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
                                color: "var(--text-secondary)",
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
                                    border: "1px solid var(--border-strong)",
                                    background: "var(--bg-surface)",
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
                                color: "var(--text-secondary)",
                            }}
                        >
                            <span>Year</span>
                            <input
                                type="text"
                                placeholder="All"
                                value={scopeYear}
                                onChange={(e) => setScopeYear(e.target.value)}
                                disabled={isRunning}
                                style={{
                                    width: "66px",
                                    padding: "6px 8px",
                                    borderRadius: "6px",
                                    border: "1px solid var(--border-strong)",
                                    background: "var(--bg-surface)",
                                }}
                                title="Optional 4-digit year to test a smaller subset first (e.g. 2024)"
                            />
                        </label>

                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "6px",
                                fontSize: "13px",
                                color: "var(--text-secondary)",
                            }}
                        >
                            <span>Folder</span>
                            <input
                                type="text"
                                placeholder="All folders"
                                value={scopeFolder}
                                onChange={(e) => setScopeFolder(e.target.value)}
                                disabled={isRunning}
                                style={{
                                    width: "120px",
                                    padding: "6px 8px",
                                    borderRadius: "6px",
                                    border: "1px solid var(--border-strong)",
                                    background: "var(--bg-surface)",
                                }}
                                title="Optional relative folder prefix to analyze incrementally"
                            />
                        </label>

                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "6px",
                                fontSize: "13px",
                                color: "var(--text-secondary)",
                            }}
                        >
                            <span>Workers</span>
                            <select
                                value={workers}
                                onChange={(e) =>
                                    setWorkers(Number(e.target.value))
                                }
                                disabled={isRunning}
                                style={{
                                    padding: "6px 8px",
                                    borderRadius: "6px",
                                    border: "1px solid var(--border-strong)",
                                    background: "var(--bg-surface)",
                                }}
                            >
                                <option value={1}>1 (gentle)</option>
                                <option value={2}>2 (Pi 4 balanced)</option>
                                <option value={3}>3 (faster)</option>
                                <option value={4}>4 (max)</option>
                            </select>
                        </label>

                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "6px",
                                fontSize: "13px",
                                color: "var(--text-secondary)",
                            }}
                        >
                            <input
                                type="checkbox"
                                checked={warmThumbnails}
                                onChange={(e) =>
                                    setWarmThumbnails(e.target.checked)
                                }
                                disabled={isRunning}
                            />
                            <span>Warm 400px thumbnails</span>
                        </label>

                        <label
                            style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "6px",
                                fontSize: "13px",
                                color: "var(--text-secondary)",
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
                        background: "var(--bg-subtle)",
                        border: "1px solid var(--border-strong)",
                        color: "var(--text-secondary)",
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
                        background: "var(--warn-bg)",
                        border: "1px solid var(--warn-border)",
                        color: "var(--warn-fg)",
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
                                ? "var(--ok-bg)"
                                : job.status === "failed"
                                  ? "var(--err-bg)"
                                  : "#e8f0fe",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "12px",
                        flexWrap: "wrap",
                        fontSize: "13px",
                    }}
                >
                    <div style={{ flex: "1 1 320px", minWidth: 0 }}>
                        <strong>
                            {job.status === "running"
                                ? job.phase_detail || "Running analysis…"
                                : job.status === "completed"
                                  ? "Analysis completed"
                                  : job.status === "cancelled"
                                    ? "Analysis cancelled"
                                    : "Analysis failed"}
                        </strong>
                        <div style={{ marginTop: "4px", color: "var(--text-secondary)" }}>
                            {job.status === "running" && (
                                <>
                                    {job.photos_processed.toLocaleString()} /{" "}
                                    {job.total_photos.toLocaleString()} photos
                                    {job.items_per_second !== null &&
                                    job.items_per_second !== undefined &&
                                    job.items_per_second > 0
                                        ? ` · ${job.items_per_second.toFixed(1)} photos/s`
                                        : ""}
                                    {job.eta_seconds !== null &&
                                    job.eta_seconds !== undefined &&
                                    job.eta_seconds > 0
                                        ? ` · ETA ~${Math.floor(job.eta_seconds / 60) > 0 ? `${Math.floor(job.eta_seconds / 60)}m ` : ""}${job.eta_seconds % 60}s`
                                        : ""}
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
                                    {Number(job.result.thumbnails_warmed ?? 0) >
                                        0 && (
                                        <>
                                            {" "}
                                            ·{" "}
                                            {Number(
                                                job.result.thumbnails_warmed,
                                            ).toLocaleString()}{" "}
                                            thumbnails cached
                                        </>
                                    )}
                                </>
                            )}
                            {job.error && <span>{job.error}</span>}
                        </div>
                        {job.status === "running" &&
                            job.progress_percent !== null &&
                            job.progress_percent !== undefined && (
                                <div
                                    style={{
                                        marginTop: "8px",
                                        display: "flex",
                                        alignItems: "center",
                                        gap: "10px",
                                    }}
                                >
                                    <div
                                        role="progressbar"
                                        aria-valuenow={Math.round(
                                            job.progress_percent,
                                        )}
                                        aria-valuemin={0}
                                        aria-valuemax={100}
                                        style={{
                                            flex: 1,
                                            height: "8px",
                                            borderRadius: "999px",
                                            background: "#cbd5e1",
                                            overflow: "hidden",
                                        }}
                                    >
                                        <div
                                            style={{
                                                width: `${Math.min(100, Math.max(0, job.progress_percent))}%`,
                                                height: "100%",
                                                background: "#2563eb",
                                                borderRadius: "999px",
                                                transition: "width 250ms ease",
                                            }}
                                        />
                                    </div>
                                    <span
                                        style={{
                                            fontSize: "12px",
                                            fontWeight: 700,
                                            color: "var(--link)",
                                            fontFamily:
                                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                                            minWidth: "46px",
                                            textAlign: "right",
                                        }}
                                    >
                                        {job.progress_percent.toFixed(1)}%
                                    </span>
                                </div>
                            )}
                    </div>

                    {isRunning && (
                        <button
                            type="button"
                            onClick={() => void handleCancelAnalysis()}
                            style={{
                                padding: "6px 12px",
                                borderRadius: "6px",
                                border: "1px solid var(--border-strong)",
                                background: "var(--bg-surface)",
                                color: "var(--text-primary)",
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
                        background: "var(--err-bg)",
                        border: "1px solid var(--err-border)",
                        color: "var(--err-fg)",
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
                        background: "var(--ok-bg)",
                        border: "1px solid var(--ok-border)",
                        color: "var(--ok-fg)",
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
                    {summary.thumbnail_cache && (
                        <KpiCard
                            label="Cached Thumbnails"
                            value={summary.thumbnail_cache.file_count.toLocaleString()}
                            sub={`${(summary.thumbnail_cache.total_bytes / (1024 * 1024)).toFixed(1)} MB (${summary.thumbnail_cache.format.toUpperCase()})`}
                        />
                    )}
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
                    borderBottom: "1px solid var(--border)",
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
                            marginBottom: "12px",
                        }}
                    >
                        <select
                            value={statusFilter}
                            onChange={(e) => {
                                setStatusFilter(e.target.value);
                                setProposalsOffset(0);
                                setProposalPageInput("1");
                                setCheckedProposalIds([]);
                            }}
                            style={selectStyle}
                        >
                            <option value="pending">Pending Review</option>
                            <option value="accepted">Accepted</option>
                            <option value="dismissed">Dismissed</option>
                            <option value="">All Statuses</option>
                        </select>

                        <select
                            value={typeFilter}
                            onChange={(e) => {
                                setTypeFilter(e.target.value);
                                setProposalsOffset(0);
                                setProposalPageInput("1");
                                setCheckedProposalIds([]);
                            }}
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
                                color: "var(--text-secondary)",
                                background: "var(--bg-subtle)",
                                border: "1px solid var(--border)",
                                borderRadius: "8px",
                                padding: "6px 10px",
                                flex: "1 1 260px",
                            }}
                        >
                            <strong>Note:</strong> Accepting a Visual Similarity
                            match records a non-destructive{" "}
                            <code>visual_variant</code> link in{" "}
                            <code>photo_derivation</code> without modifying or
                            deleting files on disk.
                        </span>
                    </div>

                    {/* Bulk Actions + Pagination Strip for Proposals */}
                    {proposalsTotal > 0 && (
                        <div
                            style={{
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                gap: "10px",
                                flexWrap: "wrap",
                                marginBottom: "14px",
                                padding: "10px 14px",
                                borderRadius: "10px",
                                background: "var(--bg-subtle)",
                                border: "1px solid var(--border)",
                                fontSize: "12.5px",
                            }}
                        >
                            <div
                                style={{
                                    display: "flex",
                                    gap: "8px",
                                    flexWrap: "wrap",
                                    alignItems: "center",
                                }}
                            >
                                {pendingOnPageIds.length > 0 && (
                                    <>
                                        <button
                                            type="button"
                                            disabled={bulkBusy}
                                            onClick={() =>
                                                setCheckedProposalIds(
                                                    pendingOnPageIds,
                                                )
                                            }
                                            style={smallActionBtnStyle}
                                        >
                                            Select Page (
                                            {pendingOnPageIds.length})
                                        </button>
                                        {activeCheckedProposalIds.length >
                                            0 && (
                                            <>
                                                <button
                                                    type="button"
                                                    disabled={bulkBusy}
                                                    onClick={() =>
                                                        setCheckedProposalIds(
                                                            [],
                                                        )
                                                    }
                                                    style={smallActionBtnStyle}
                                                >
                                                    Clear (
                                                    {
                                                        activeCheckedProposalIds.length
                                                    }
                                                    )
                                                </button>
                                                <button
                                                    type="button"
                                                    disabled={bulkBusy}
                                                    onClick={() =>
                                                        void handleBulkSelected(
                                                            "accept",
                                                        )
                                                    }
                                                    style={{
                                                        ...smallActionBtnStyle,
                                                        background: "#16a34a",
                                                        borderColor: "#16a34a",
                                                        color: "#ffffff",
                                                    }}
                                                >
                                                    Accept Selected (
                                                    {
                                                        activeCheckedProposalIds.length
                                                    }
                                                    )
                                                </button>
                                                <button
                                                    type="button"
                                                    disabled={bulkBusy}
                                                    onClick={() =>
                                                        void handleBulkSelected(
                                                            "dismiss",
                                                        )
                                                    }
                                                    style={smallActionBtnStyle}
                                                >
                                                    Dismiss Selected
                                                </button>
                                            </>
                                        )}
                                    </>
                                )}

                                {(statusFilter === "pending" ||
                                    statusFilter === "") &&
                                    (typeFilter === "" ||
                                        typeFilter === "visual_duplicate") &&
                                    (summary?.proposals.pending_by_type
                                        .visual_duplicate ?? 0) > 0 && (
                                        <button
                                            type="button"
                                            disabled={bulkBusy}
                                            onClick={() =>
                                                void handleAcceptAllExactVisual()
                                            }
                                            style={{
                                                ...smallActionBtnStyle,
                                                borderColor: "#86efac",
                                                background: "var(--ok-bg)",
                                                color: "#15803d",
                                            }}
                                        >
                                            Accept All Exact Matches (pHash d=0)
                                        </button>
                                    )}
                            </div>

                            {(() => {
                                const totalPages = Math.max(
                                    1,
                                    Math.ceil(
                                        proposalsTotal / PROPOSALS_PAGE_SIZE,
                                    ),
                                );
                                const currentPage =
                                    Math.floor(
                                        proposalsOffset / PROPOSALS_PAGE_SIZE,
                                    ) + 1;
                                const jumpTo = (p: number) => {
                                    const clamped = Math.min(
                                        totalPages,
                                        Math.max(1, p),
                                    );
                                    setProposalsOffset(
                                        (clamped - 1) * PROPOSALS_PAGE_SIZE,
                                    );
                                    setProposalPageInput(String(clamped));
                                    setCheckedProposalIds([]);
                                };
                                return (
                                    <div
                                        style={{
                                            display: "flex",
                                            gap: "8px",
                                            alignItems: "center",
                                            flexWrap: "wrap",
                                            color: "var(--text-secondary)",
                                        }}
                                    >
                                        <span>
                                            {(
                                                proposalsOffset + 1
                                            ).toLocaleString()}
                                            –
                                            {Math.min(
                                                proposalsOffset +
                                                    proposals.length,
                                                proposalsTotal,
                                            ).toLocaleString()}{" "}
                                            of{" "}
                                            <strong>
                                                {proposalsTotal.toLocaleString()}
                                            </strong>
                                        </span>
                                        {totalPages > 1 && (
                                            <>
                                                <button
                                                    type="button"
                                                    disabled={
                                                        proposalsOffset === 0
                                                    }
                                                    onClick={() =>
                                                        jumpTo(currentPage - 1)
                                                    }
                                                    style={smallActionBtnStyle}
                                                >
                                                    ← Prev
                                                </button>
                                                <form
                                                    onSubmit={(e) => {
                                                        e.preventDefault();
                                                        const n =
                                                            Number(
                                                                proposalPageInput,
                                                            );
                                                        if (
                                                            Number.isInteger(n)
                                                        ) {
                                                            jumpTo(n);
                                                        }
                                                    }}
                                                    style={{
                                                        display: "inline-flex",
                                                        alignItems: "center",
                                                        gap: "4px",
                                                    }}
                                                >
                                                    <span>Page</span>
                                                    <input
                                                        type="number"
                                                        min={1}
                                                        max={totalPages}
                                                        value={
                                                            proposalPageInput
                                                        }
                                                        onChange={(e) =>
                                                            setProposalPageInput(
                                                                e.target.value,
                                                            )
                                                        }
                                                        style={{
                                                            width: "56px",
                                                            padding: "3px 6px",
                                                            borderRadius: "6px",
                                                            border: "1px solid var(--border-strong)",
                                                            fontSize: "12px",
                                                        }}
                                                    />
                                                    <span>
                                                        / {totalPages}
                                                    </span>
                                                </form>
                                                <button
                                                    type="button"
                                                    disabled={
                                                        currentPage >=
                                                        totalPages
                                                    }
                                                    onClick={() =>
                                                        jumpTo(currentPage + 1)
                                                    }
                                                    style={smallActionBtnStyle}
                                                >
                                                    Next →
                                                </button>
                                            </>
                                        )}
                                    </div>
                                );
                            })()}
                        </div>
                    )}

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
                                            background: "var(--bg-surface)",
                                            border: activeCheckedSet.has(
                                                prop.id,
                                            )
                                                ? "1px solid #2563eb"
                                                : "1px solid #e2e8f0",
                                            boxShadow: activeCheckedSet.has(
                                                prop.id,
                                            )
                                                ? "0 0 0 2px #dbeafe"
                                                : undefined,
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
                                                alignItems: "flex-start",
                                            }}
                                        >
                                            {prop.status === "pending" && (
                                                <input
                                                    type="checkbox"
                                                    aria-label={`Select proposal #${prop.id}`}
                                                    checked={activeCheckedSet.has(
                                                        prop.id,
                                                    )}
                                                    onChange={() =>
                                                        toggleProposalCheck(
                                                            prop.id,
                                                        )
                                                    }
                                                    style={{
                                                        width: "18px",
                                                        height: "18px",
                                                        marginTop: "4px",
                                                        cursor: "pointer",
                                                        accentColor: "#2563eb",
                                                    }}
                                                />
                                            )}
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
                                                            color: "var(--text-muted)",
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
                                                        color: "var(--text-primary)",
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
                                                            color: "var(--text-secondary)",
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
                                                            color: "var(--text-secondary)",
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
                                                                    color: "var(--text-secondary)",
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
                                                        border: "1px solid var(--border-strong)",
                                                        background: "var(--bg-surface)",
                                                        color: "var(--text-secondary)",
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
                            alignItems: "center",
                            justifyContent: "space-between",
                            marginBottom: "16px",
                        }}
                    >
                        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
                            <select
                                value={clusterTypeFilter}
                                onChange={(e) => {
                                    setClusterTypeFilter(e.target.value);
                                    setClustersOffset(0);
                                }}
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

                        {clustersTotal > CLUSTERS_PAGE_SIZE && (
                            <div
                                style={{
                                    display: "flex",
                                    gap: "8px",
                                    alignItems: "center",
                                    fontSize: "12.5px",
                                    color: "var(--text-secondary)",
                                }}
                            >
                                <span>
                                    {(clustersOffset + 1).toLocaleString()}–
                                    {Math.min(
                                        clustersOffset + clusters.length,
                                        clustersTotal,
                                    ).toLocaleString()}{" "}
                                    of {clustersTotal.toLocaleString()}
                                </span>
                                <button
                                    type="button"
                                    disabled={clustersOffset === 0}
                                    onClick={() =>
                                        setClustersOffset((o) =>
                                            Math.max(0, o - CLUSTERS_PAGE_SIZE),
                                        )
                                    }
                                    style={smallActionBtnStyle}
                                >
                                    ← Prev
                                </button>
                                <button
                                    type="button"
                                    disabled={
                                        clustersOffset + CLUSTERS_PAGE_SIZE >=
                                        clustersTotal
                                    }
                                    onClick={() =>
                                        setClustersOffset(
                                            (o) => o + CLUSTERS_PAGE_SIZE,
                                        )
                                    }
                                    style={smallActionBtnStyle}
                                >
                                    Next →
                                </button>
                            </div>
                        )}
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
                                        background: "var(--bg-surface)",
                                        border: "1px solid var(--border)",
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
                                                    color: "var(--text-muted)",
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
                                border: "1px solid var(--border-strong)",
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
                                background: "var(--bg-surface)",
                                border: "1px solid var(--border)",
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
                                    borderBottom: "1px solid var(--border-subtle)",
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
                                            color: "var(--text-muted)",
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
                                            color: "var(--text-secondary)",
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
                                <p style={{ color: "var(--text-muted)", margin: 0 }}>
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
                                                border: "1px solid var(--border)",
                                                borderRadius: "10px",
                                                padding: "10px",
                                                background: "var(--bg-subtle)",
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
                                                    color: "var(--text-muted)",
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
                background: "var(--bg-surface)",
                border: "1px solid var(--border)",
                borderRadius: "12px",
                padding: "16px 18px",
            }}
        >
            <div
                style={{
                    fontSize: "12px",
                    fontWeight: 600,
                    color: "var(--text-muted)",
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
                    color: "var(--text-primary)",
                    marginTop: "6px",
                }}
            >
                {value}
            </div>
            <div
                style={{
                    fontSize: "12px",
                    color: "var(--text-muted)",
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
    border: "1px solid var(--border-strong)",
    background: "var(--bg-surface)",
    fontSize: "13px",
    color: "var(--text-primary)",
};

const smallActionBtnStyle = {
    padding: "5px 10px",
    borderRadius: "6px",
    border: "1px solid var(--border-strong)",
    background: "var(--bg-surface)",
    color: "var(--text-primary)",
    fontSize: "12px",
    fontWeight: 600,
    cursor: "pointer",
};

const badgeStyle = {
    display: "inline-block",
    padding: "3px 8px",
    borderRadius: "999px",
    background: "var(--accent-soft)",
    color: "var(--link)",
    fontSize: "11px",
    fontWeight: 700,
};

const emptyCardStyle = {
    background: "var(--bg-surface)",
    border: "1px dashed #cbd5e1",
    borderRadius: "12px",
    padding: "32px 20px",
    textAlign: "center" as const,
    color: "var(--text-muted)",
    fontSize: "14px",
};

export default Analysis;
