import { useEffect, useState } from "react";

import {
    addPhotoPerson,
    addPhotosToCollection,
    addPhotoTag,
    bulkAddPerson,
    bulkAddTag,
    clearPhotoRating,
    getPhotoPreviewUrl,
    removePhotoFromCollection,
    removePhotoPerson,
    removePhotoTag,
    setPhotoRating,
    type CollectionItem,
    type PhotoCardItem,
} from "../api/collections";
import {
    buttonStyle,
    cardStyle,
    formatTimestamp,
    inputStyle,
    monoStyle,
    StatusBadge,
} from "../pages/inspector/shared";

interface PhotoGalleryProps {
    photos: PhotoCardItem[];
    collections: CollectionItem[];
    onChanged: () => void;
    activeCollectionId?: number;
}

export function PhotoGallery({
    photos,
    collections,
    onChanged,
    activeCollectionId,
}: PhotoGalleryProps) {
    const [selectedId, setSelectedId] = useState<number | null>(null);
    const [selectMode, setSelectMode] = useState(false);
    const [checkedIds, setCheckedIds] = useState<number[]>([]);
    const [bulkCollectionId, setBulkCollectionId] = useState("");
    const [bulkTag, setBulkTag] = useState("");
    const [bulkPerson, setBulkPerson] = useState("");
    const [bulkBusy, setBulkBusy] = useState(false);
    const [bulkNotice, setBulkNotice] = useState<string | null>(null);
    const [bulkError, setBulkError] = useState<string | null>(null);

    const visiblePhotoIds = new Set(photos.map((p) => p.id));
    const activeCheckedIds = checkedIds.filter((id) => visiblePhotoIds.has(id));
    const activeCheckedSet = new Set(activeCheckedIds);

    const selectedIndex =
        selectedId !== null
            ? photos.findIndex((p) => p.id === selectedId)
            : -1;
    const selectedPhoto = selectedIndex >= 0 ? photos[selectedIndex] : null;

    const goPrev = () => {
        if (selectedIndex > 0) {
            setSelectedId(photos[selectedIndex - 1].id);
        }
    };

    const goNext = () => {
        if (selectedIndex >= 0 && selectedIndex < photos.length - 1) {
            setSelectedId(photos[selectedIndex + 1].id);
        }
    };

    useEffect(() => {
        if (selectedId === null) {
            return;
        }
        const onKey = (e: KeyboardEvent) => {
            const target = e.target as HTMLElement | null;
            const isTyping =
                target &&
                (target.tagName === "INPUT" ||
                    target.tagName === "TEXTAREA" ||
                    target.tagName === "SELECT");

            if (e.key === "Escape") {
                setSelectedId(null);
            } else if (!isTyping && e.key === "ArrowLeft") {
                if (selectedIndex > 0) {
                    e.preventDefault();
                    setSelectedId(photos[selectedIndex - 1].id);
                }
            } else if (!isTyping && e.key === "ArrowRight") {
                if (selectedIndex >= 0 && selectedIndex < photos.length - 1) {
                    e.preventDefault();
                    setSelectedId(photos[selectedIndex + 1].id);
                }
            }
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [selectedId, selectedIndex, photos]);

    const toggleChecked = (photoId: number) => {
        setCheckedIds((prev) =>
            prev.includes(photoId)
                ? prev.filter((id) => id !== photoId)
                : [...prev, photoId],
        );
    };

    const handleBulkCollection = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!bulkCollectionId || activeCheckedIds.length === 0) return;
        setBulkBusy(true);
        setBulkError(null);
        setBulkNotice(null);
        try {
            const colId = Number(bulkCollectionId);
            const res = await addPhotosToCollection(colId, activeCheckedIds);
            const colName =
                collections.find((c) => c.id === colId)?.name ?? "collection";
            setBulkNotice(
                `Added ${res.added_count} photo(s) to "${colName}".`,
            );
            setBulkCollectionId("");
            onChanged();
        } catch (err: unknown) {
            setBulkError(
                err instanceof Error
                    ? err.message
                    : "Could not add selected photos to collection.",
            );
        } finally {
            setBulkBusy(false);
        }
    };

    const handleBulkTag = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!bulkTag.trim() || activeCheckedIds.length === 0) return;
        setBulkBusy(true);
        setBulkError(null);
        setBulkNotice(null);
        try {
            const res = await bulkAddTag(activeCheckedIds, bulkTag.trim());
            setBulkNotice(
                `Applied tag #${res.name} to ${res.added_count} photo(s).`,
            );
            setBulkTag("");
            onChanged();
        } catch (err: unknown) {
            setBulkError(
                err instanceof Error
                    ? err.message
                    : "Could not tag selected photos.",
            );
        } finally {
            setBulkBusy(false);
        }
    };

    const handleBulkPerson = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!bulkPerson.trim() || activeCheckedIds.length === 0) return;
        setBulkBusy(true);
        setBulkError(null);
        setBulkNotice(null);
        try {
            const res = await bulkAddPerson(
                activeCheckedIds,
                bulkPerson.trim(),
            );
            setBulkNotice(
                `Tagged "${res.name}" on ${res.added_count} photo(s).`,
            );
            setBulkPerson("");
            onChanged();
        } catch (err: unknown) {
            setBulkError(
                err instanceof Error
                    ? err.message
                    : "Could not tag person on selected photos.",
            );
        } finally {
            setBulkBusy(false);
        }
    };

    return (
        <>
            {/* Compact Multi-Select & Bulk Action Bar */}
            {photos.length > 0 && (
                <div
                    style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: "8px",
                        marginBottom: "12px",
                    }}
                >
                    <div
                        style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "10px",
                            flexWrap: "wrap",
                        }}
                    >
                        <div
                            style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "8px",
                                flexWrap: "wrap",
                            }}
                        >
                            <button
                                type="button"
                                onClick={() => {
                                    if (selectMode) {
                                        setSelectMode(false);
                                        setCheckedIds([]);
                                        setBulkNotice(null);
                                        setBulkError(null);
                                    } else {
                                        setSelectMode(true);
                                    }
                                }}
                                style={{
                                    ...buttonStyle,
                                    background: selectMode
                                        ? "#2563eb"
                                        : "var(--bg-surface)",
                                    color: selectMode ? "#ffffff" : "var(--text-primary)",
                                    borderColor: selectMode
                                        ? "#2563eb"
                                        : "var(--border-strong)",
                                    fontSize: "12.5px",
                                    padding: "5px 11px",
                                }}
                            >
                                {selectMode ? "Done Selecting" : "Select Photos"}
                            </button>

                            {(selectMode || activeCheckedIds.length > 0) && (
                                <>
                                    <button
                                        type="button"
                                        onClick={() =>
                                            setCheckedIds(
                                                photos.map((p) => p.id),
                                            )
                                        }
                                        style={{
                                            ...buttonStyle,
                                            fontSize: "12px",
                                            padding: "5px 10px",
                                        }}
                                    >
                                        Select Page ({photos.length})
                                    </button>
                                    {activeCheckedIds.length > 0 && (
                                        <button
                                            type="button"
                                            onClick={() => setCheckedIds([])}
                                            style={{
                                                ...buttonStyle,
                                                fontSize: "12px",
                                                padding: "5px 10px",
                                            }}
                                        >
                                            Clear ({activeCheckedIds.length})
                                        </button>
                                    )}
                                </>
                            )}
                        </div>

                        {bulkNotice && (
                            <span
                                style={{
                                    fontSize: "12.5px",
                                    color: "var(--ok-fg)",
                                    fontWeight: 600,
                                }}
                            >
                                {bulkNotice}
                            </span>
                        )}
                        {bulkError && (
                            <span
                                style={{
                                    fontSize: "12.5px",
                                    color: "var(--err-fg)",
                                    fontWeight: 600,
                                }}
                            >
                                {bulkError}
                            </span>
                        )}
                    </div>

                    {activeCheckedIds.length > 0 && (
                        <div
                            style={{
                                ...cardStyle,
                                padding: "10px 14px",
                                background: "var(--accent-soft)",
                                borderColor: "var(--accent-border)",
                                display: "flex",
                                gap: "12px",
                                flexWrap: "wrap",
                                alignItems: "center",
                            }}
                        >
                            <strong
                                style={{ fontSize: "13px", color: "var(--link)" }}
                            >
                                {activeCheckedIds.length} selected:
                            </strong>

                            {collections.length > 0 && (
                                <form
                                    onSubmit={(e) =>
                                        void handleBulkCollection(e)
                                    }
                                    style={{ display: "flex", gap: "6px" }}
                                >
                                    <select
                                        value={bulkCollectionId}
                                        onChange={(e) =>
                                            setBulkCollectionId(e.target.value)
                                        }
                                        disabled={bulkBusy}
                                        style={{
                                            ...inputStyle,
                                            padding: "5px 8px",
                                            fontSize: "12px",
                                        }}
                                    >
                                        <option value="">
                                            Add to collection…
                                        </option>
                                        {collections.map((c) => (
                                            <option
                                                key={c.id}
                                                value={String(c.id)}
                                            >
                                                {c.name}
                                            </option>
                                        ))}
                                    </select>
                                    <button
                                        type="submit"
                                        disabled={bulkBusy || !bulkCollectionId}
                                        style={{
                                            ...buttonStyle,
                                            padding: "5px 10px",
                                            fontSize: "12px",
                                        }}
                                    >
                                        Add
                                    </button>
                                </form>
                            )}

                            <form
                                onSubmit={(e) => void handleBulkTag(e)}
                                style={{ display: "flex", gap: "6px" }}
                            >
                                <input
                                    type="text"
                                    placeholder="Bulk tag…"
                                    value={bulkTag}
                                    onChange={(e) => setBulkTag(e.target.value)}
                                    disabled={bulkBusy}
                                    style={{
                                        ...inputStyle,
                                        padding: "5px 8px",
                                        width: "130px",
                                        fontSize: "12px",
                                    }}
                                />
                                <button
                                    type="submit"
                                    disabled={bulkBusy || !bulkTag.trim()}
                                    style={{
                                        ...buttonStyle,
                                        padding: "5px 10px",
                                        fontSize: "12px",
                                    }}
                                >
                                    Tag
                                </button>
                            </form>

                            <form
                                onSubmit={(e) => void handleBulkPerson(e)}
                                style={{ display: "flex", gap: "6px" }}
                            >
                                <input
                                    type="text"
                                    placeholder="Bulk person…"
                                    value={bulkPerson}
                                    onChange={(e) =>
                                        setBulkPerson(e.target.value)
                                    }
                                    disabled={bulkBusy}
                                    style={{
                                        ...inputStyle,
                                        padding: "5px 8px",
                                        width: "130px",
                                        fontSize: "12px",
                                    }}
                                />
                                <button
                                    type="submit"
                                    disabled={bulkBusy || !bulkPerson.trim()}
                                    style={{
                                        ...buttonStyle,
                                        padding: "5px 10px",
                                        fontSize: "12px",
                                    }}
                                >
                                    Add Person
                                </button>
                            </form>
                        </div>
                    )}
                </div>
            )}

            <div
                style={{
                    display: "grid",
                    gridTemplateColumns:
                        "repeat(auto-fill, minmax(225px, 1fr))",
                    gap: "14px",
                }}
            >
                {photos.map((photo) => (
                    <PhotoTile
                        key={photo.id}
                        photo={photo}
                        selectMode={selectMode}
                        checked={activeCheckedSet.has(photo.id)}
                        onToggleCheck={() => toggleChecked(photo.id)}
                        onSelect={() => {
                            if (selectMode) {
                                toggleChecked(photo.id);
                            } else {
                                setSelectedId(photo.id);
                            }
                        }}
                        activeCollectionId={activeCollectionId}
                        onRemoveFromCollection={
                            activeCollectionId !== undefined
                                ? async () => {
                                      await removePhotoFromCollection(
                                          activeCollectionId,
                                          photo.id,
                                      );
                                      onChanged();
                                  }
                                : undefined
                        }
                    />
                ))}
            </div>

            {selectedPhoto && (
                <PhotoLightbox
                    key={selectedPhoto.id}
                    photo={selectedPhoto}
                    index={selectedIndex}
                    total={photos.length}
                    onPrev={selectedIndex > 0 ? goPrev : undefined}
                    onNext={
                        selectedIndex < photos.length - 1 ? goNext : undefined
                    }
                    collections={collections}
                    onClose={() => setSelectedId(null)}
                    onChanged={onChanged}
                />
            )}
        </>
    );
}

function PhotoTile({
    photo,
    selectMode,
    checked,
    onToggleCheck,
    onSelect,
    activeCollectionId,
    onRemoveFromCollection,
}: {
    photo: PhotoCardItem;
    selectMode: boolean;
    checked: boolean;
    onToggleCheck: () => void;
    onSelect: () => void;
    activeCollectionId?: number;
    onRemoveFromCollection?: () => Promise<void>;
}) {
    const [imgFailed, setImgFailed] = useState(false);

    return (
        <article
            className="bilder-inspector-tile"
            style={{
                ...cardStyle,
                padding: 0,
                overflow: "hidden",
                display: "flex",
                flexDirection: "column",
                borderColor: checked ? "#2563eb" : undefined,
                boxShadow: checked ? "0 0 0 2px #93c5fd" : undefined,
            }}
        >
            <div style={{ position: "relative" }}>
                <button
                    type="button"
                    onClick={onSelect}
                    style={{
                        border: "none",
                        padding: 0,
                        background: "#0f172a",
                        aspectRatio: "4 / 3",
                        width: "100%",
                        cursor: "pointer",
                        position: "relative",
                        overflow: "hidden",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                    }}
                >
                    {photo.previewable && !imgFailed ? (
                        <img
                            src={getPhotoPreviewUrl(photo.id, "thumb")}
                            alt={
                                photo.title ??
                                photo.primary_filename ??
                                `Photo #${photo.id}`
                            }
                            loading="lazy"
                            decoding="async"
                            onError={() => setImgFailed(true)}
                            style={{
                                width: "100%",
                                height: "100%",
                                objectFit: "cover",
                                display: "block",
                            }}
                        />
                    ) : (
                        <div
                            style={{
                                color: "#94a3b8",
                                fontSize: "12.5px",
                                textAlign: "center",
                                padding: "12px",
                            }}
                        >
                            <div
                                style={{
                                    fontWeight: 700,
                                    fontSize: "15px",
                                    color: "#e2e8f0",
                                }}
                            >
                                {photo.formats.join(" + ") || "PHOTO"}
                            </div>
                            <div style={{ marginTop: "4px" }}>
                                {photo.status === "missing"
                                    ? "Missing on disk"
                                    : "No web preview"}
                            </div>
                        </div>
                    )}

                    <span
                        style={{
                            position: "absolute",
                            top: "8px",
                            left: selectMode || checked ? "36px" : "8px",
                            padding: "2px 6px",
                            borderRadius: "5px",
                            background: "rgba(15, 23, 42, 0.72)",
                            color: "#f8fafc",
                            fontSize: "11px",
                            fontWeight: 600,
                            fontFamily:
                                "ui-monospace, SFMono-Regular, Menlo, monospace",
                        }}
                    >
                        #{photo.id}
                    </span>

                    {photo.formats.length > 0 && (
                        <span
                            style={{
                                position: "absolute",
                                top: "8px",
                                right: "8px",
                                padding: "2px 6px",
                                borderRadius: "5px",
                                background: "rgba(15, 23, 42, 0.72)",
                                color: "#e2e8f0",
                                fontSize: "10.5px",
                                fontWeight: 600,
                            }}
                        >
                            {photo.formats.join("+")}
                        </span>
                    )}
                </button>

                {(selectMode || checked) && (
                    <input
                        type="checkbox"
                        aria-label={`Select photo #${photo.id}`}
                        checked={checked}
                        onChange={onToggleCheck}
                        style={{
                            position: "absolute",
                            top: "8px",
                            left: "8px",
                            width: "18px",
                            height: "18px",
                            cursor: "pointer",
                            accentColor: "#2563eb",
                        }}
                    />
                )}
            </div>

            <div
                style={{
                    padding: "10px 12px",
                    display: "flex",
                    flexDirection: "column",
                    gap: "4px",
                    fontSize: "12.5px",
                    flex: 1,
                }}
            >
                <div
                    style={{
                        fontWeight: 600,
                        color: "var(--text-primary)",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                    }}
                    title={photo.title ?? photo.primary_rel_path ?? undefined}
                >
                    {photo.title ??
                        photo.primary_filename ??
                        `Photo #${photo.id}`}
                </div>

                <div style={{ color: "var(--text-muted)", fontSize: "11.5px" }}>
                    {photo.captured_at
                        ? formatTimestamp(photo.captured_at).slice(0, 16)
                        : "Undated"}
                    {photo.camera_model ? ` · ${photo.camera_model}` : ""}
                </div>

                {(photo.tags.length > 0 ||
                    photo.people.length > 0 ||
                    photo.has_gps) && (
                    <div
                        style={{
                            display: "flex",
                            flexWrap: "wrap",
                            gap: "4px",
                            marginTop: "4px",
                        }}
                    >
                        {photo.has_gps && (
                            <StatusBadge value="exif" label="GPS" />
                        )}
                        {photo.people.slice(0, 2).map((p) => (
                            <StatusBadge key={p} value="file_moved" label={p} />
                        ))}
                        {photo.tags.slice(0, 2).map((t) => (
                            <StatusBadge
                                key={t}
                                value="classified"
                                label={`#${t}`}
                            />
                        ))}
                    </div>
                )}

                {activeCollectionId !== undefined && onRemoveFromCollection && (
                    <div style={{ marginTop: "6px" }}>
                        <button
                            type="button"
                            onClick={() => void onRemoveFromCollection()}
                            style={{
                                ...buttonStyle,
                                padding: "3px 8px",
                                fontSize: "11px",
                            }}
                        >
                            Remove from collection
                        </button>
                    </div>
                )}
            </div>
        </article>
    );
}

function PhotoLightbox({
    photo,
    index,
    total,
    onPrev,
    onNext,
    collections,
    onClose,
    onChanged,
}: {
    photo: PhotoCardItem;
    index: number;
    total: number;
    onPrev?: () => void;
    onNext?: () => void;
    collections: CollectionItem[];
    onClose: () => void;
    onChanged: () => void;
}) {
    const [newTag, setNewTag] = useState("");
    const [newPerson, setNewPerson] = useState("");
    const [targetColId, setTargetColId] = useState("");
    const [actionError, setActionError] = useState<string | null>(null);
    const [imgFailed, setImgFailed] = useState(false);

    const handleAddTag = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!newTag.trim()) return;
        setActionError(null);
        try {
            await addPhotoTag(photo.id, newTag.trim());
            setNewTag("");
            onChanged();
        } catch (err: unknown) {
            setActionError(
                err instanceof Error ? err.message : "Could not add tag.",
            );
        }
    };

    const handleAddPerson = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!newPerson.trim()) return;
        setActionError(null);
        try {
            await addPhotoPerson(photo.id, newPerson.trim());
            setNewPerson("");
            onChanged();
        } catch (err: unknown) {
            setActionError(
                err instanceof Error ? err.message : "Could not add person.",
            );
        }
    };

    const handleAddToCollection = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!targetColId) return;
        setActionError(null);
        try {
            await addPhotosToCollection(Number(targetColId), [photo.id]);
            setTargetColId("");
            onChanged();
        } catch (err: unknown) {
            setActionError(
                err instanceof Error
                    ? err.message
                    : "Could not add to collection.",
            );
        }
    };

    return (
        <div
            role="dialog"
            aria-modal="true"
            onClick={onClose}
            style={{
                position: "fixed",
                inset: 0,
                background: "rgba(15, 23, 42, 0.72)",
                zIndex: 50,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                padding: "24px",
            }}
        >
            <div
                onClick={(e) => e.stopPropagation()}
                style={{
                    background: "var(--bg-surface)",
                    borderRadius: "12px",
                    maxWidth: "1060px",
                    width: "100%",
                    maxHeight: "90vh",
                    display: "grid",
                    gridTemplateColumns:
                        "minmax(320px, 1.4fr) minmax(280px, 1fr)",
                    overflow: "hidden",
                    boxShadow: "0 20px 50px rgba(0, 0, 0, 0.35)",
                }}
            >
                <div
                    style={{
                        background: "#0f172a",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        minHeight: "360px",
                        maxHeight: "90vh",
                        position: "relative",
                    }}
                >
                    {photo.previewable && !imgFailed ? (
                        <img
                            src={getPhotoPreviewUrl(photo.id, "medium")}
                            alt={
                                photo.title ??
                                photo.primary_filename ??
                                `Photo #${photo.id}`
                            }
                            onError={() => setImgFailed(true)}
                            style={{
                                maxWidth: "100%",
                                maxHeight: "90vh",
                                objectFit: "contain",
                            }}
                        />
                    ) : (
                        <div
                            style={{
                                color: "#cbd5e1",
                                textAlign: "center",
                                padding: "24px",
                            }}
                        >
                            <div style={{ fontSize: "18px", fontWeight: 700 }}>
                                {photo.formats.join(" + ") || "PHOTO"}
                            </div>
                            <p style={{ color: "#94a3b8", fontSize: "13px" }}>
                                Preview not available for this format or state.
                            </p>
                        </div>
                    )}

                    {onPrev && (
                        <button
                            type="button"
                            aria-label="Previous photo"
                            title="Previous photo (←)"
                            onClick={onPrev}
                            style={{
                                position: "absolute",
                                left: "12px",
                                top: "50%",
                                transform: "translateY(-50%)",
                                width: "36px",
                                height: "36px",
                                borderRadius: "999px",
                                border: "1px solid rgba(255,255,255,0.25)",
                                background: "rgba(15, 23, 42, 0.72)",
                                color: "#ffffff",
                                fontSize: "16px",
                                cursor: "pointer",
                            }}
                        >
                            ←
                        </button>
                    )}

                    {onNext && (
                        <button
                            type="button"
                            aria-label="Next photo"
                            title="Next photo (→)"
                            onClick={onNext}
                            style={{
                                position: "absolute",
                                right: "12px",
                                top: "50%",
                                transform: "translateY(-50%)",
                                width: "36px",
                                height: "36px",
                                borderRadius: "999px",
                                border: "1px solid rgba(255,255,255,0.25)",
                                background: "rgba(15, 23, 42, 0.72)",
                                color: "#ffffff",
                                fontSize: "16px",
                                cursor: "pointer",
                            }}
                        >
                            →
                        </button>
                    )}

                    <span
                        style={{
                            position: "absolute",
                            bottom: "10px",
                            left: "50%",
                            transform: "translateX(-50%)",
                            padding: "3px 10px",
                            borderRadius: "999px",
                            background: "rgba(15, 23, 42, 0.72)",
                            color: "#e2e8f0",
                            fontSize: "11.5px",
                        }}
                    >
                        {index + 1} / {total} · ← / → to navigate · Esc to close
                    </span>
                </div>

                <div
                    style={{
                        padding: "20px",
                        overflowY: "auto",
                        display: "flex",
                        flexDirection: "column",
                        gap: "14px",
                        fontSize: "13px",
                    }}
                >
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "flex-start",
                            gap: "8px",
                        }}
                    >
                        <div>
                            <h2 style={{ margin: 0, fontSize: "17px" }}>
                                {photo.title ?? `Photo #${photo.id}`}
                            </h2>
                            <div
                                style={{
                                    ...monoStyle,
                                    fontSize: "11.5px",
                                    color: "var(--text-muted)",
                                    marginTop: "3px",
                                    overflowWrap: "anywhere",
                                }}
                            >
                                {photo.primary_rel_path}
                            </div>
                        </div>
                        <button
                            type="button"
                            onClick={onClose}
                            style={{ ...buttonStyle, padding: "4px 9px" }}
                        >
                            ✕
                        </button>
                    </div>

                    <div
                        style={{
                            display: "flex",
                            gap: "6px",
                            flexWrap: "wrap",
                            alignItems: "center",
                        }}
                    >
                        <StatusBadge value={photo.status} />
                        {photo.formats.map((f) => (
                            <StatusBadge key={f} value="excluded" label={f} />
                        ))}
                        {photo.has_gps && (
                            <StatusBadge value="exif" label="GPS" />
                        )}
                        {photo.previewable && (
                            <a
                                href={getPhotoPreviewUrl(photo.id, "full")}
                                target="_blank"
                                rel="noreferrer"
                                style={{
                                    color: "var(--text-secondary)",
                                    fontWeight: 600,
                                    fontSize: "12px",
                                    textDecoration: "none",
                                }}
                            >
                                Full Original ↗
                            </a>
                        )}
                        <a
                            href={`#/database/photos/${photo.id}`}
                            onClick={onClose}
                            style={{
                                color: "var(--link)",
                                fontWeight: 600,
                                textDecoration: "none",
                                marginLeft: "auto",
                            }}
                        >
                            Inspect provenance →
                        </a>
                    </div>

                    <dl
                        style={{
                            display: "grid",
                            gridTemplateColumns: "max-content 1fr",
                            gap: "6px 14px",
                            margin: 0,
                        }}
                    >
                        <dt style={{ color: "var(--text-muted)" }}>Captured</dt>
                        <dd style={{ margin: 0 }}>
                            {photo.captured_at
                                ? formatTimestamp(photo.captured_at)
                                : "—"}
                        </dd>
                        <dt style={{ color: "var(--text-muted)" }}>Camera</dt>
                        <dd style={{ margin: 0 }}>
                            {photo.camera_model ?? photo.camera_make ?? "—"}
                        </dd>
                        {photo.lens_model && (
                            <>
                                <dt style={{ color: "var(--text-muted)" }}>Lens</dt>
                                <dd style={{ margin: 0 }}>
                                    {photo.lens_model}
                                </dd>
                            </>
                        )}
                        {photo.width && photo.height && (
                            <>
                                <dt style={{ color: "var(--text-muted)" }}>Dimensions</dt>
                                <dd style={{ margin: 0, ...monoStyle }}>
                                    {photo.width}×{photo.height}
                                </dd>
                            </>
                        )}
                        {photo.has_gps &&
                            photo.gps_latitude !== null &&
                            photo.gps_longitude !== null && (
                                <>
                                    <dt style={{ color: "var(--text-muted)" }}>GPS</dt>
                                    <dd
                                        style={{
                                            margin: 0,
                                            display: "flex",
                                            alignItems: "center",
                                            gap: "8px",
                                            flexWrap: "wrap",
                                        }}
                                    >
                                        <span style={monoStyle}>
                                            {photo.gps_latitude.toFixed(5)},{" "}
                                            {photo.gps_longitude.toFixed(5)}
                                        </span>
                                        <a
                                            href={`https://www.openstreetmap.org/?mlat=${photo.gps_latitude}&mlon=${photo.gps_longitude}#map=14/${photo.gps_latitude}/${photo.gps_longitude}`}
                                            target="_blank"
                                            rel="noreferrer"
                                            style={{
                                                color: "var(--link)",
                                                fontWeight: 600,
                                                fontSize: "12px",
                                                textDecoration: "none",
                                            }}
                                        >
                                            Open Map ↗
                                        </a>
                                    </dd>
                                </>
                            )}
                    </dl>

                    {actionError && (
                        <div style={{ color: "var(--err-fg)", fontSize: "12px" }}>
                            {actionError}
                        </div>
                    )}

                    {/* Quick Rating (ADR 0002 reversible manual override) */}
                    <div
                        style={{
                            borderTop: "1px solid var(--border)",
                            paddingTop: "10px",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "8px",
                        }}
                    >
                        <strong style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                            Rating
                        </strong>
                        <div style={{ display: "flex", alignItems: "center", gap: "3px" }}>
                            {[1, 2, 3, 4, 5].map((star) => {
                                const filled = (photo.rating ?? 0) >= star;
                                return (
                                    <button
                                        key={star}
                                        type="button"
                                        title={
                                            photo.rating === star
                                                ? "Click to clear rating override"
                                                : `Rate ${star} star${star === 1 ? "" : "s"}`
                                        }
                                        onClick={() => {
                                            setActionError(null);
                                            const req =
                                                photo.rating === star
                                                    ? clearPhotoRating(photo.id)
                                                    : setPhotoRating(photo.id, star);
                                            void req
                                                .then(() => onChanged())
                                                .catch((err: unknown) =>
                                                    setActionError(
                                                        err instanceof Error
                                                            ? err.message
                                                            : "Could not update rating.",
                                                    ),
                                                );
                                        }}
                                        style={{
                                            border: "none",
                                            background: "transparent",
                                            cursor: "pointer",
                                            fontSize: "16px",
                                            lineHeight: 1,
                                            padding: "2px",
                                            color: filled ? "#f59e0b" : "#cbd5e1",
                                        }}
                                    >
                                        ★
                                    </button>
                                );
                            })}
                        </div>
                    </div>

                    {/* Tags */}
                    <div
                        style={{
                            borderTop: "1px solid var(--border)",
                            paddingTop: "10px",
                        }}
                    >
                        <strong style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                            Tags
                        </strong>
                        <div
                            style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "6px",
                                margin: "6px 0",
                            }}
                        >
                            {photo.tags.length === 0 && (
                                <span
                                    style={{
                                        color: "#94a3b8",
                                        fontSize: "12px",
                                    }}
                                >
                                    None
                                </span>
                            )}
                            {photo.tags.map((tag) => (
                                <span
                                    key={tag}
                                    style={{
                                        display: "inline-flex",
                                        alignItems: "center",
                                        gap: "4px",
                                        padding: "2px 7px",
                                        borderRadius: "999px",
                                        background: "var(--accent-soft)",
                                        border: "1px solid var(--accent-border)",
                                        color: "var(--link)",
                                        fontSize: "11.5px",
                                        fontWeight: 600,
                                    }}
                                >
                                    #{tag}
                                    {photo.manual_tags.includes(tag) && (
                                        <button
                                            type="button"
                                            onClick={() =>
                                                void removePhotoTag(
                                                    photo.id,
                                                    tag,
                                                ).then(onChanged)
                                            }
                                            style={{
                                                border: "none",
                                                background: "transparent",
                                                color: "var(--link)",
                                                cursor: "pointer",
                                                padding: 0,
                                            }}
                                        >
                                            ×
                                        </button>
                                    )}
                                </span>
                            ))}
                        </div>
                        <form
                            onSubmit={(e) => void handleAddTag(e)}
                            style={{ display: "flex", gap: "6px" }}
                        >
                            <input
                                type="text"
                                placeholder="Add tag…"
                                value={newTag}
                                onChange={(e) => setNewTag(e.target.value)}
                                style={{
                                    ...inputStyle,
                                    padding: "5px 8px",
                                    flex: 1,
                                    fontSize: "12px",
                                }}
                            />
                            <button
                                type="submit"
                                style={{
                                    ...buttonStyle,
                                    padding: "5px 10px",
                                    fontSize: "12px",
                                }}
                            >
                                Add
                            </button>
                        </form>
                    </div>

                    {/* People */}
                    <div
                        style={{
                            borderTop: "1px solid var(--border)",
                            paddingTop: "10px",
                        }}
                    >
                        <strong style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                            People
                        </strong>
                        <div
                            style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "6px",
                                margin: "6px 0",
                            }}
                        >
                            {photo.people.length === 0 && (
                                <span
                                    style={{
                                        color: "#94a3b8",
                                        fontSize: "12px",
                                    }}
                                >
                                    None
                                </span>
                            )}
                            {photo.people.map((person) => (
                                <span
                                    key={person}
                                    style={{
                                        display: "inline-flex",
                                        alignItems: "center",
                                        gap: "4px",
                                        padding: "2px 7px",
                                        borderRadius: "999px",
                                        background: "var(--purple-bg)",
                                        border: "1px solid var(--purple-border)",
                                        color: "var(--purple-fg)",
                                        fontSize: "11.5px",
                                        fontWeight: 600,
                                    }}
                                >
                                    {person}
                                    <button
                                        type="button"
                                        onClick={() =>
                                            void removePhotoPerson(
                                                photo.id,
                                                person,
                                            ).then(onChanged)
                                        }
                                        style={{
                                            border: "none",
                                            background: "transparent",
                                            color: "var(--purple-fg)",
                                            cursor: "pointer",
                                            padding: 0,
                                        }}
                                    >
                                        ×
                                    </button>
                                </span>
                            ))}
                        </div>
                        <form
                            onSubmit={(e) => void handleAddPerson(e)}
                            style={{ display: "flex", gap: "6px" }}
                        >
                            <input
                                type="text"
                                placeholder="Add person…"
                                value={newPerson}
                                onChange={(e) => setNewPerson(e.target.value)}
                                style={{
                                    ...inputStyle,
                                    padding: "5px 8px",
                                    flex: 1,
                                    fontSize: "12px",
                                }}
                            />
                            <button
                                type="submit"
                                style={{
                                    ...buttonStyle,
                                    padding: "5px 10px",
                                    fontSize: "12px",
                                }}
                            >
                                Add
                            </button>
                        </form>
                    </div>

                    {/* Collections */}
                    <div
                        style={{
                            borderTop: "1px solid var(--border)",
                            paddingTop: "10px",
                        }}
                    >
                        <strong style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                            Collections
                        </strong>
                        <div
                            style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "6px",
                                margin: "6px 0",
                            }}
                        >
                            {photo.collections.length === 0 && (
                                <span
                                    style={{
                                        color: "#94a3b8",
                                        fontSize: "12px",
                                    }}
                                >
                                    Not in any collection
                                </span>
                            )}
                            {photo.collections.map((c) => (
                                <span
                                    key={c.id}
                                    style={{
                                        display: "inline-flex",
                                        alignItems: "center",
                                        gap: "4px",
                                        padding: "2px 7px",
                                        borderRadius: "999px",
                                        background: "var(--ok-bg)",
                                        border: "1px solid var(--ok-border)",
                                        color: "var(--ok-fg)",
                                        fontSize: "11.5px",
                                        fontWeight: 600,
                                    }}
                                >
                                    {c.name}
                                    <button
                                        type="button"
                                        onClick={() =>
                                            void removePhotoFromCollection(
                                                c.id,
                                                photo.id,
                                            ).then(onChanged)
                                        }
                                        style={{
                                            border: "none",
                                            background: "transparent",
                                            color: "var(--ok-fg)",
                                            cursor: "pointer",
                                            padding: 0,
                                        }}
                                    >
                                        ×
                                    </button>
                                </span>
                            ))}
                        </div>
                        {collections.length > 0 && (
                            <form
                                onSubmit={(e) => void handleAddToCollection(e)}
                                style={{ display: "flex", gap: "6px" }}
                            >
                                <select
                                    value={targetColId}
                                    onChange={(e) =>
                                        setTargetColId(e.target.value)
                                    }
                                    style={{
                                        ...inputStyle,
                                        padding: "5px 8px",
                                        flex: 1,
                                        fontSize: "12px",
                                    }}
                                >
                                    <option value="">Add to collection…</option>
                                    {collections.map((c) => (
                                        <option key={c.id} value={String(c.id)}>
                                            {c.name}
                                        </option>
                                    ))}
                                </select>
                                <button
                                    type="submit"
                                    disabled={!targetColId}
                                    style={{
                                        ...buttonStyle,
                                        padding: "5px 10px",
                                        fontSize: "12px",
                                    }}
                                >
                                    Add
                                </button>
                            </form>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
}
