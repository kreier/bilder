import type { SectionId } from "../layouts/AppLayout";

interface PlaceholderPageProps {
    title: string;
    subtitle: string;
    stage: string;
    plannedItems: string[];
    onNavigate?: (section: SectionId) => void;
}

function PlaceholderPage({
    title,
    subtitle,
    stage,
    plannedItems,
    onNavigate,
}: PlaceholderPageProps) {
    return (
        <section>
            <div style={{ marginBottom: "28px" }}>
                <div
                    style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "12px",
                        flexWrap: "wrap",
                    }}
                >
                    <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                        {title}
                    </h1>
                    <span
                        style={{
                            padding: "4px 10px",
                            borderRadius: "999px",
                            fontSize: "12px",
                            fontWeight: 600,
                            background: "#e8eaed",
                            color: "var(--text-secondary)",
                        }}
                    >
                        {stage}
                    </span>
                </div>
                <p style={{ marginTop: "8px", color: "var(--text-muted)" }}>
                    {subtitle}
                </p>
            </div>

            <div
                style={{
                    background: "var(--bg-surface)",
                    border: "1px dashed #c4c7c5",
                    borderRadius: "10px",
                    padding: "28px",
                }}
            >
                <h2 style={{ marginTop: 0, fontSize: "18px" }}>
                    Not implemented yet
                </h2>
                <p style={{ color: "var(--text-muted)", fontSize: "14px" }}>
                    This workspace tile is reserved for upcoming Bilder
                    capabilities:
                </p>
                <ul
                    style={{
                        margin: "12px 0 0",
                        paddingLeft: "20px",
                        color: "var(--text-secondary)",
                        fontSize: "14px",
                        lineHeight: 1.7,
                    }}
                >
                    {plannedItems.map((item) => (
                        <li key={item}>{item}</li>
                    ))}
                </ul>

                {onNavigate && (
                    <div
                        style={{
                            marginTop: "20px",
                            display: "flex",
                            gap: "10px",
                            flexWrap: "wrap",
                        }}
                    >
                        <button
                            type="button"
                            onClick={() => onNavigate("browse")}
                            style={{
                                padding: "8px 14px",
                                borderRadius: "7px",
                                border: "1px solid var(--border-strong)",
                                background: "var(--bg-surface)",
                                color: "var(--text-primary)",
                                fontSize: "13px",
                                fontWeight: 500,
                                cursor: "pointer",
                            }}
                        >
                            Go to Browse (Source Explorer)
                        </button>
                        <button
                            type="button"
                            onClick={() => onNavigate("overview")}
                            style={{
                                padding: "8px 14px",
                                borderRadius: "7px",
                                border: "1px solid var(--border-strong)",
                                background: "var(--bg-surface)",
                                color: "var(--text-primary)",
                                fontSize: "13px",
                                fontWeight: 500,
                                cursor: "pointer",
                            }}
                        >
                            Back to Overview
                        </button>
                    </div>
                )}
            </div>
        </section>
    );
}

export default PlaceholderPage;
