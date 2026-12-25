import type { ReactNode } from "react";

export type SectionId =
    | "overview"
    | "browse"
    | "search"
    | "timeline"
    | "collections"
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
    { id: "search", label: "Search" },
    { id: "timeline", label: "Timeline" },
    { id: "collections", label: "Collections" },
];

const informationNavigation: NavItem[] = [
    { id: "scans", label: "Scans" },
    { id: "database", label: "Database" },
    { id: "diagnostics", label: "Diagnostics" },
    { id: "system", label: "System" },
];

interface AppLayoutProps {
    activeSection: SectionId;
    onNavigate: (section: SectionId) => void;
    children: ReactNode;
}

function AppLayout({
    activeSection,
    onNavigate,
    children,
}: AppLayoutProps) {
    return (
        <div
            style={{
                minHeight: "100vh",
                display: "flex",
                background: "#f5f6f8",
                color: "#202124",
                fontFamily:
                    "system-ui, -apple-system, BlinkMacSystemFont, " +
                    '"Segoe UI", sans-serif',
            }}
        >
            <aside
                style={{
                    width: "230px",
                    flexShrink: 0,
                    background: "#ffffff",
                    borderRight: "1px solid #dfe1e5",
                    padding: "24px 16px",
                    boxSizing: "border-box",
                }}
            >
                <div
                    style={{
                        fontSize: "24px",
                        fontWeight: 700,
                        marginBottom: "32px",
                        padding: "0 12px",
                    }}
                >
                    <a
                        href="#/overview"
                        onClick={(event) => {
                            event.preventDefault();
                            onNavigate("overview");
                        }}
                        style={{
                            color: "inherit",
                            textDecoration: "none",
                        }}
                    >
                        bilder
                    </a>
                </div>

                <nav>
                    <NavigationSection
                        items={primaryNavigation}
                        activeSection={activeSection}
                        onNavigate={onNavigate}
                    />

                    <div
                        style={{
                            marginTop: "28px",
                            marginBottom: "8px",
                            padding: "0 12px",
                            fontSize: "11px",
                            fontWeight: 700,
                            textTransform: "uppercase",
                            letterSpacing: "0.08em",
                            color: "#73777d",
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
            </aside>

            <main
                style={{
                    flex: 1,
                    minWidth: 0,
                    padding: "32px 40px",
                    boxSizing: "border-box",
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
                gap: "4px",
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
                        style={{
                            display: "block",
                            padding: "9px 12px",
                            borderRadius: "7px",
                            textDecoration: "none",
                            fontSize: "14px",
                            fontWeight: active ? 600 : 400,
                            color: active ? "#202124" : "#5f6368",
                            background: active ? "#e8eaed" : "transparent",
                        }}
                    >
                        {item.label}
                    </a>
                );
            })}
        </div>
    );
}

export default AppLayout;
