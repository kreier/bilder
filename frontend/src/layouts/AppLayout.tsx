import type { ReactNode } from "react";

export type SectionId =
    | "overview"
    | "browse"
    | "preservation"
    | "search"
    | "timeline"
    | "map"
    | "collections"
    | "analysis"
    | "statistics"
    | "scans"
    | "database"
    | "diagnostics"
    | "system";

interface NavItem {
    id: SectionId;
    label: string;
}

const primaryNavigation: NavItem[] = [
    { id: "overview", label: "Overview" },
    { id: "browse", label: "Browse" },
    { id: "preservation", label: "Preservation" },
    { id: "search", label: "Search" },
    { id: "timeline", label: "Timeline" },
    { id: "map", label: "Map" },
    { id: "collections", label: "Collections" },
    { id: "analysis", label: "Analysis" },
];

const informationNavigation: NavItem[] = [
    { id: "statistics", label: "Statistics" },
    { id: "scans", label: "Scans" },
    { id: "database", label: "Database" },
    { id: "diagnostics", label: "Diagnostics" },
    { id: "system", label: "System" },
];

interface AppLayoutProps {
    activeSection: SectionId;
    onNavigate: (section: SectionId) => void;
    version: string;
    children: ReactNode;
}

function AppLayout({
    activeSection,
    onNavigate,
    version,
    children,
}: AppLayoutProps) {
    return (
        <div
            style={{
                minHeight: "100vh",
                display: "flex",
                background: "#f8fafc",
                color: "#0f172a",
            }}
        >
            <aside
                style={{
                    width: "242px",
                    flexShrink: 0,
                    position: "sticky",
                    top: 0,
                    height: "100vh",
                    display: "flex",
                    flexDirection: "column",
                    justifyContent: "space-between",
                    background: "#ffffff",
                    borderRight: "1px solid #e2e8f0",
                    padding: "22px 16px 16px",
                    overflowY: "auto",
                }}
            >
                <div>
                    <a
                        href="#/overview"
                        onClick={(event) => {
                            event.preventDefault();
                            onNavigate("overview");
                        }}
                        style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: "10px",
                            marginBottom: "28px",
                            padding: "4px 10px",
                            textDecoration: "none",
                        }}
                    >
                        <BrandMark />
                        <span className="bilder-brand-wordmark">Bilder</span>
                    </a>

                    <nav aria-label="Primary navigation">
                        <NavigationSection
                            items={primaryNavigation}
                            activeSection={activeSection}
                            onNavigate={onNavigate}
                        />

                        <div
                            style={{
                                marginTop: "24px",
                                marginBottom: "8px",
                                padding: "0 12px",
                                fontSize: "11px",
                                fontWeight: 700,
                                textTransform: "uppercase",
                                letterSpacing: "0.08em",
                                color: "#94a3b8",
                            }}
                        >
                            Information
                        </div>

                        <NavigationSection
                            items={informationNavigation}
                            activeSection={activeSection}
                            onNavigate={onNavigate}
                        />
                    </nav>
                </div>

                <div
                    style={{
                        paddingTop: "14px",
                        paddingLeft: "12px",
                        borderTop: "1px solid #f1f5f9",
                        fontFamily:
                            "ui-monospace, SFMono-Regular, Menlo, monospace",
                        fontSize: "12px",
                        color: "#94a3b8",
                    }}
                >
                    v{version}
                </div>
            </aside>

            <main
                style={{
                    flex: 1,
                    minWidth: 0,
                    padding: "32px 40px",
                }}
            >
                {children}
            </main>
        </div>
    );
}

interface NavigationSectionProps {
    items: NavItem[];
    activeSection: SectionId;
    onNavigate: (section: SectionId) => void;
}

function NavigationSection({
    items,
    activeSection,
    onNavigate,
}: NavigationSectionProps) {
    return (
        <div
            style={{
                display: "flex",
                flexDirection: "column",
                gap: "3px",
            }}
        >
            {items.map((item) => {
                const active = item.id === activeSection;

                return (
                    <a
                        key={item.id}
                        href={`#/${item.id}`}
                        onClick={(event) => {
                            event.preventDefault();
                            onNavigate(item.id);
                        }}
                        className={
                            active
                                ? "bilder-nav-link is-active"
                                : "bilder-nav-link"
                        }
                    >
                        <NavIcon id={item.id} active={active} />
                        <span>{item.label}</span>
                    </a>
                );
            })}
        </div>
    );
}

function BrandMark() {
    return (
        <svg
            width="28"
            height="28"
            viewBox="0 0 28 28"
            fill="none"
            aria-hidden="true"
        >
            <defs>
                <linearGradient
                    id="bilder-mark-grad"
                    x1="2"
                    y1="2"
                    x2="26"
                    y2="26"
                    gradientUnits="userSpaceOnUse"
                >
                    <stop offset="0%" stopColor="#1e3a8a" />
                    <stop offset="55%" stopColor="#2563eb" />
                    <stop offset="100%" stopColor="#06b6d4" />
                </linearGradient>
            </defs>
            <rect
                x="1.5"
                y="1.5"
                width="25"
                height="25"
                rx="7"
                fill="url(#bilder-mark-grad)"
            />
            <path
                d="M9.2 10.5L10.7 8.8H17.3L18.8 10.5H20.3C21.1 10.5 21.8 11.2 21.8 12V18.3C21.8 19.1 21.1 19.8 20.3 19.8H7.7C6.9 19.8 6.2 19.1 6.2 18.3V12C6.2 11.2 6.9 10.5 7.7 10.5H9.2Z"
                stroke="#ffffff"
                strokeWidth="1.6"
                strokeLinejoin="round"
            />
            <circle
                cx="14"
                cy="15"
                r="2.7"
                stroke="#ffffff"
                strokeWidth="1.6"
            />
        </svg>
    );
}

function NavIcon({ id, active }: { id: SectionId; active: boolean }) {
    const color = active ? "#2563eb" : "#64748b";
    const common = {
        width: 17,
        height: 17,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: color,
        strokeWidth: 1.9,
        strokeLinecap: "round" as const,
        strokeLinejoin: "round" as const,
        "aria-hidden": true,
    };

    switch (id) {
        case "overview":
            return (
                <svg {...common}>
                    <rect x="3" y="3" width="7" height="7" rx="1.5" />
                    <rect x="14" y="3" width="7" height="7" rx="1.5" />
                    <rect x="3" y="14" width="7" height="7" rx="1.5" />
                    <rect x="14" y="14" width="7" height="7" rx="1.5" />
                </svg>
            );
        case "browse":
            return (
                <svg {...common}>
                    <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" />
                </svg>
            );
        case "preservation":
            return (
                <svg {...common}>
                    <path d="M12 3l7 4v5c0 5-3.5 8-7 9-3.5-1-7-4-7-9V7l7-4z" />
                    <path d="M9.5 12.2l1.8 1.8 3.6-3.8" />
                </svg>
            );
        case "search":
            return (
                <svg {...common}>
                    <circle cx="11" cy="11" r="7" />
                    <path d="M21 21l-4.3-4.3" />
                </svg>
            );
        case "timeline":
            return (
                <svg {...common}>
                    <rect x="3" y="4" width="18" height="17" rx="2" />
                    <path d="M8 2v4M16 2v4M3 10h18" />
                </svg>
            );
        case "map":
            return (
                <svg {...common}>
                    <path d="M12 21s-6-5.3-6-10a6 6 0 1 1 12 0c0 4.7-6 10-6 10z" />
                    <circle cx="12" cy="11" r="2.2" />
                </svg>
            );
        case "collections":
            return (
                <svg {...common}>
                    <rect x="3" y="5" width="14" height="14" rx="2" />
                    <path d="M7 3h12a2 2 0 0 1 2 2v12" />
                </svg>
            );
        case "analysis":
            return (
                <svg {...common}>
                    <path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2L12 3z" />
                    <path d="M19 3v4M17 5h4" />
                </svg>
            );
        case "statistics":
            return (
                <svg {...common}>
                    <path d="M4 20h16" />
                    <rect x="6" y="11" width="3" height="6" rx="0.5" />
                    <rect x="10.5" y="7" width="3" height="10" rx="0.5" />
                    <rect x="15" y="4" width="3" height="13" rx="0.5" />
                </svg>
            );
        case "scans":
            return (
                <svg {...common}>
                    <path d="M3 12a9 9 0 1 0 3-6.7L3 8" />
                    <path d="M3 3v5h5" />
                </svg>
            );
        case "database":
            return (
                <svg {...common}>
                    <ellipse cx="12" cy="5" rx="8" ry="3" />
                    <path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5" />
                    <path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" />
                </svg>
            );
        case "diagnostics":
            return (
                <svg {...common}>
                    <path d="M3 12h4l3-7 4 14 3-7h4" />
                </svg>
            );
        case "system":
            return (
                <svg {...common}>
                    <circle cx="12" cy="12" r="3" />
                    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
                </svg>
            );
    }
}

export default AppLayout;
