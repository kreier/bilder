import { useEffect, useState } from "react";

import { getHealth } from "./api/client";
import AppLayout, { type SectionId } from "./layouts/AppLayout";
import Analysis from "./pages/Analysis";
import Browse from "./pages/Browse";
import Collections from "./pages/Collections";
import Database from "./pages/Database";
import Diagnostics from "./pages/Diagnostics";
import MapView from "./pages/MapView";
import Overview from "./pages/Overview";
import Preservation from "./pages/Preservation";
import Scans from "./pages/Scans";
import Search from "./pages/Search";
import Statistics from "./pages/Statistics";
import System from "./pages/System";
import Timeline from "./pages/Timeline";

const VALID_SECTIONS = new Set<SectionId>([
    "overview",
    "browse",
    "preservation",
    "search",
    "timeline",
    "map",
    "collections",
    "analysis",
    "statistics",
    "scans",
    "database",
    "diagnostics",
    "system",
]);

function readSectionFromHash(): SectionId {
    const raw = window.location.hash.replace(/^#\/?/, "").trim();
    const topSegment = raw.split(/[/?]/)[0]?.toLowerCase() ?? "";
    if (VALID_SECTIONS.has(topSegment as SectionId)) {
        return topSegment as SectionId;
    }
    return "overview";
}

function App() {
    const [activeSection, setActiveSection] = useState<SectionId>(() =>
        readSectionFromHash(),
    );
    const [version, setVersion] = useState("1.0.0");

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
                return <Overview onNavigate={navigate} />;
            case "browse":
                return <Browse onNavigate={navigate} />;
            case "preservation":
                return <Preservation />;
            case "search":
                return <Search />;
            case "timeline":
                return <Timeline />;
            case "map":
                return <MapView />;
            case "collections":
                return <Collections />;
            case "analysis":
                return <Analysis />;
            case "statistics":
                return <Statistics />;
            case "scans":
                return <Scans />;
            case "database":
                return <Database />;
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
