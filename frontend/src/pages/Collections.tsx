import { useEffect, useState } from "react";

import {
    createCollection,
    deleteCollection,
    getCollections,
    getPhotoPreviewUrl,
    searchCatalogue,
    type CollectionItem,
    type SearchResponse,
} from "../api/collections";
import { PhotoGallery } from "../components/PhotoGallery";
import {
    BackBar,
    buttonStyle,
    cardStyle,
    EmptyState,
    ErrorBanner,
    inputStyle,
    StatusBadge,
} from "./inspector/shared";

function Collections() {
    const [collections, setCollections] = useState<CollectionItem[] | null>(null);
    const [selectedId, setSelectedId] = useState<number | null>(null);
    const [albumPhotos, setAlbumPhotos] = useState<SearchResponse | null>(null);
    const [newName, setNewName] = useState("");
    const [newDesc, setNewDesc] = useState("");
    const [creating, setCreating] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [reloadTick, setReloadTick] = useState(0);

    useEffect(() => {
        let active = true;
        getCollections()
            .then((res) => {
                if (active) {
                    setError(null);
                    setCollections(res.collections);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load collections.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [reloadTick]);

    useEffect(() => {
        if (selectedId === null) {
            return;
        }
        let active = true;
        searchCatalogue({ collection_id: selectedId, limit: 120 })
            .then((res) => {
                if (active) {
                    setError(null);
                    setAlbumPhotos(res);
                }
            })
            .catch((err: unknown) => {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : "Could not load collection photos.",
                    );
                }
            });
        return () => {
            active = false;
        };
    }, [selectedId, reloadTick]);

    const handleCreate = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!newName.trim()) return;
        setCreating(true);
        setError(null);
        try {
            await createCollection(newName.trim(), newDesc.trim() || undefined);
            setNewName("");
            setNewDesc("");
            setReloadTick((t) => t + 1);
        } catch (err: unknown) {
            setError(
                err instanceof Error ? err.message : "Could not create collection.",
            );
        } finally {
            setCreating(false);
        }
    };

    const handleDelete = async (col: CollectionItem) => {
        if (
            !window.confirm(
                `Delete virtual collection "${col.name}"? (No photo files on disk will be touched.)`,
            )
        ) {
            return;
        }
        setError(null);
        try {
            await deleteCollection(col.id);
            if (selectedId === col.id) {
                setSelectedId(null);
                setAlbumPhotos(null);
            }
            setReloadTick((t) => t + 1);
        } catch (err: unknown) {
            setError(
                err instanceof Error ? err.message : "Could not delete collection.",
            );
        }
    };

    const selectedCollection =
        selectedId !== null
            ? (collections?.find((c) => c.id === selectedId) ?? null)
            : null;

    if (selectedCollection) {
        return (
            <section>
                <BackBar
                    label="Back to Collections"
                    onBack={() => {
                        setSelectedId(null);
                        setAlbumPhotos(null);
                    }}
                    right={
                        <button
                            type="button"
                            onClick={() => void handleDelete(selectedCollection)}
                            style={{
                                ...buttonStyle,
                                color: "#b91c1c",
                                borderColor: "#fecaca",
                            }}
                        >
                            Delete Collection
                        </button>
                    }
                />

                <div style={{ marginBottom: "20px" }}>
                    <h1 style={{ margin: 0, fontSize: "28px" }}>
                        {selectedCollection.name}
                    </h1>
                    {selectedCollection.description && (
                        <p style={{ marginTop: "6px", color: "#64748b" }}>
                            {selectedCollection.description}
                        </p>
                    )}
                    <p style={{ marginTop: "6px", fontSize: "13px", color: "#64748b" }}>
                        {selectedCollection.photo_count} logical photo(s) · Virtual
                        collection (files on disk remain untouched)
                    </p>
                </div>

                {error && <ErrorBanner message={error} />}
                {!albumPhotos && <p style={{ color: "#64748b" }}>Loading photos…</p>}
                {albumPhotos && albumPhotos.photos.length === 0 && (
                    <EmptyState message="This collection is empty. Open any photo in Search or Timeline to add it here." />
                )}
                {albumPhotos && albumPhotos.photos.length > 0 && (
                    <PhotoGallery
                        photos={albumPhotos.photos}
                        collections={collections ?? []}
                        activeCollectionId={selectedCollection.id}
                        onChanged={() => setReloadTick((t) => t + 1)}
                    />
                )}
            </section>
        );
    }

    return (
        <section>
            <div style={{ marginBottom: "22px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                    <h1 style={{ margin: 0, fontSize: "32px", lineHeight: 1.2 }}>
                        Collections
                    </h1>
                    <StatusBadge value="classified" label="Stage 5" />
                </div>
                <p style={{ marginTop: "8px", color: "#64748b", fontSize: "14.5px" }}>
                    Virtual albums grouping logical Photos across folders without
                    moving or modifying any canonical files on disk.
                </p>
            </div>

            <form
                onSubmit={(e) => void handleCreate(e)}
                style={{
                    ...cardStyle,
                    marginBottom: "22px",
                    display: "flex",
                    gap: "10px",
                    flexWrap: "wrap",
                    alignItems: "center",
                }}
            >
                <input
                    type="text"
                    placeholder="New collection name (e.g. Best of 2023)"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    style={{ ...inputStyle, minWidth: "220px", flex: "1 1 220px" }}
                />
                <input
                    type="text"
                    placeholder="Optional description"
                    value={newDesc}
                    onChange={(e) => setNewDesc(e.target.value)}
                    style={{ ...inputStyle, minWidth: "220px", flex: "1 1 220px" }}
                />
                <button
                    type="submit"
                    disabled={creating || !newName.trim()}
                    style={{
                        ...buttonStyle,
                        background: "#2563eb",
                        color: "#ffffff",
                        borderColor: "#1d4ed8",
                    }}
                >
                    {creating ? "Creating…" : "Create Collection"}
                </button>
            </form>

            {error && <ErrorBanner message={error} />}
            {!error && collections === null && (
                <p style={{ color: "#64748b" }}>Loading collections…</p>
            )}
            {!error && collections !== null && collections.length === 0 && (
                <EmptyState message="No virtual collections yet. Create one above, then add photos from Search or Timeline." />
            )}

            {!error && collections !== null && collections.length > 0 && (
                <div
                    style={{
                        display: "grid",
                        gridTemplateColumns:
                            "repeat(auto-fill, minmax(260px, 1fr))",
                        gap: "16px",
                    }}
                >
                    {collections.map((col) => (
                        <article
                            key={col.id}
                            className="bilder-inspector-tile"
                            style={{
                                ...cardStyle,
                                padding: 0,
                                overflow: "hidden",
                                display: "flex",
                                flexDirection: "column",
                            }}
                        >
                            <button
                                type="button"
                                onClick={() => setSelectedId(col.id)}
                                style={{
                                    border: "none",
                                    padding: 0,
                                    background: "#0f172a",
                                    aspectRatio: "16 / 10",
                                    width: "100%",
                                    cursor: "pointer",
                                    overflow: "hidden",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "center",
                                    color: "#94a3b8",
                                    fontSize: "13px",
                                }}
                            >
                                {col.cover_photo_id ? (
                                    <img
                                        src={getPhotoPreviewUrl(col.cover_photo_id)}
                                        alt={col.name}
                                        loading="lazy"
                                        style={{
                                            width: "100%",
                                            height: "100%",
                                            objectFit: "cover",
                                        }}
                                    />
                                ) : (
                                    <span>Empty collection</span>
                                )}
                            </button>

                            <div
                                style={{
                                    padding: "14px 16px",
                                    display: "flex",
                                    flexDirection: "column",
                                    gap: "6px",
                                }}
                            >
                                <div
                                    style={{
                                        display: "flex",
                                        justifyContent: "space-between",
                                        alignItems: "center",
                                        gap: "8px",
                                    }}
                                >
                                    <button
                                        type="button"
                                        onClick={() => setSelectedId(col.id)}
                                        style={{
                                            border: "none",
                                            background: "transparent",
                                            padding: 0,
                                            fontSize: "16px",
                                            fontWeight: 700,
                                            color: "#0f172a",
                                            cursor: "pointer",
                                            textAlign: "left",
                                        }}
                                    >
                                        {col.name}
                                    </button>
                                    <StatusBadge
                                        value="classified"
                                        label={`${col.photo_count} photo${col.photo_count === 1 ? "" : "s"}`}
                                    />
                                </div>
                                {col.description && (
                                    <p
                                        style={{
                                            margin: 0,
                                            fontSize: "13px",
                                            color: "#64748b",
                                        }}
                                    >
                                        {col.description}
                                    </p>
                                )}
                            </div>
                        </article>
                    ))}
                </div>
            )}
        </section>
    );
}

export default Collections;
