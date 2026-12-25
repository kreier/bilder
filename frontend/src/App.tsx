import { useEffect, useState } from "react";

import { getHealth } from "./api/client";
import AppLayout, { type SectionId } from "./layouts/AppLayout";
import Browse from "./pages/Browse";
import Diagnostics from "./pages/Diagnostics";
import Overview from "./pages/Overview";
import PlaceholderPage from "./pages/PlaceholderPage";
import Scans from "./pages/Scans";
import System from "./pages/System";

const VALID_SECTIONS = new Set<SectionId>([
    "overview",
    "browse",
    "search",
    "timeline",
    "collections",
    "scans",
    "database",
    "diagnostics",
    "system",
]);

function readSectionFromHash(): SectionId {
    const raw = window.location.hash.replace(/^#\/?/, "").trim().toLowerCase();
    if (VALID_SECTIONS.has(raw as SectionId)) {
        return raw as SectionId;
    }
    return "overview";
}

function App() {
    const [activeSection, setActiveSection] = useState<SectionId>(() =>
        readSectionFromHash(),
    );
    const [version, setVersion] = useState("0.2.3");

    useEffect(() => {
        const handleHashChange = () => {
            setActiveSection(readSectionFromHash());
        };
        window.addEventListener("hashchange", handleHashChange);
        return () => window.removeEventListener("hashchange", handleHashChange);
    }, []);

    useEffect(() => {
        let active = true;
        getHealth()
            .then((health) => {
                if (!active) {
                    return;
                }
                if (health.version) {
                    setVersion(health.version);
                }
            })
            .catch(() => {
                // Keep fallback version when backend is unreachable.
            });
        return () => {
            active = false;
        };
    }, []);

    const navigate = (section: SectionId) => {
        setActiveSection(section);
        const targetHash = `#/${section}`;
        if (window.location.hash !== targetHash) {
            window.location.hash = targetHash;
        }
    };

    const renderPage = () => {
        switch (activeSection) {
            case "overview":
                return <Overview />;
            case "browse":
                return <Browse onNavigate={navigate} />;
            case "search":
                return (
                    <PlaceholderPage
                        title="Search"
                        subtitle="Structured search across the Bilder catalogue."
                        stage="Planned — Stage 5"
                        plannedItems={[
                            "Filter by capture date, camera, lens, and file format",
                            "Filter by source location, preservation state, and duplicates",
                            "Search tags, people, locations, and collections",
                        ]}
                        onNavigate={navigate}
                    />
                );
            case "timeline":
                return (
                    <PlaceholderPage
                        title="Timeline"
                        subtitle="Chronological browsing of cataloged photographs."
                        stage="Planned — Stage 5"
                        plannedItems={[
                            "Year / month / day jump navigation across the archive",
                            "Reconciled capture dates from EXIF, XMP, and filesystem provenance",
                            "Thumbnail strip previews without touching canonical originals",
                        ]}
                        onNavigate={navigate}
                    />
                );
            case "collections":
                return (
                    <PlaceholderPage
                        title="Collections"
                        subtitle="Curated albums and virtual groupings."
                        stage="Planned — Stage 5"
                        plannedItems={[
                            "Organize logical Photos across folders without moving files on disk",
                            "Track albums imported from external sources such as Apple Photos",
                            "Review duplicate and derivative groupings before any storage action",
                        ]}
                        onNavigate={navigate}
                    />
                );
            case "scans":
                return <Scans />;
            case "database":
                return (
                    <PlaceholderPage
                        title="Database"
                        subtitle="Read-only Data Inspector for the Phase 2 SQLite catalogue."
                        stage="Next — Stage 2B"
                        plannedItems={[
                            "Inspect logical Photos, physical Files, FileVersions, and PhotoDerivations",
                            "Browse unclassified Findings, ScanRoots, ScanRuns, and append-only ScanEvents",
                            "Click cross-entity links to trace provenance without writing SQL",
                        ]}
                        onNavigate={navigate}
                    />
                );
            case "diagnostics":
                return <Diagnostics />;
            case "system":
                return <System />;
        }
    };

    return (
        <AppLayout
            activeSection={activeSection}
            onNavigate={navigate}
            version={version}
        >
            {renderPage()}
        </AppLayout>
    );
}

export default App;
