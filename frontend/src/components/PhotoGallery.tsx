import { useEffect, useState } from "react";

import {
    addPhotoPerson,
    addPhotosToCollection,
    addPhotoTag,
    getPhotoPreviewUrl,
    removePhotoFromCollection,
    removePhotoPerson,
    removePhotoTag,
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
    const selectedPhoto =
        selectedId !== null
            ? (photos.find((p) => p.id === selectedId) ?? null)
            : null;

    useEffect(() => {
        if (selectedId === null) {
            return;
        }
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "Escape") {
                setSelectedId(null);
            }
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [selectedId]);

    return (
        <>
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
                        onSelect={() => setSelectedId(photo.id)}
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
                    photo={selectedPhoto}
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
    onSelect,
    activeCollectionId,
    onRemoveFromCollection,
}: {
    photo: PhotoCardItem;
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
            }}
        >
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
                        src={getPhotoPreviewUrl(photo.id)}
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
                        <div style={{ fontWeight: 700, fontSize: "15px", color: "#e2e8f0" }}>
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
                        left: "8px",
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
                        color: "#0f172a",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                    }}
                    title={photo.title ?? photo.primary_rel_path ?? undefined}
                >
                    {photo.title ?? photo.primary_filename ?? `Photo #${photo.id}`}
                </div>

                <div style={{ color: "#64748b", fontSize: "11.5px" }}>
                    {photo.captured_at
                        ? formatTimestamp(photo.captured_at).slice(0, 16)
                        : "Undated"}
                    {photo.camera_model ? ` · ${photo.camera_model}` : ""}
                </div>

                {(photo.tags.length > 0 || photo.people.length > 0 || photo.has_gps) && (
                    <div
                        style={{
                            display: "flex",
                            flexWrap: "wrap",
                            gap: "4px",
                            marginTop: "4px",
                        }}
                    >
                        {photo.has_gps && <StatusBadge value="exif" label="GPS" />}
                        {photo.people.slice(0, 2).map((p) => (
                            <StatusBadge key={p} value="file_moved" label={p} />
                        ))}
                        {photo.tags.slice(0, 2).map((t) => (
                            <StatusBadge key={t} value="classified" label={`#${t}`} />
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
    collections,
    onClose,
    onChanged,
}: {
    photo: PhotoCardItem;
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
            setActionError(err instanceof Error ? err.message : "Could not add tag.");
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
                err instanceof Error ? err.message : "Could not add to collection.",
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
                    background: "#ffffff",
                    borderRadius: "12px",
                    maxWidth: "1060px",
                    width: "100%",
                    maxHeight: "90vh",
                    display: "grid",
                    gridTemplateColumns: "minmax(320px, 1.4fr) minmax(280px, 1fr)",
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
                    }}
                >
                    {photo.previewable && !imgFailed ? (
                        <img
                            src={getPhotoPreviewUrl(photo.id)}
                            alt={photo.title ?? photo.primary_filename ?? `Photo #${photo.id}`}
                            onError={() => setImgFailed(true)}
                            style={{
                                maxWidth: "100%",
                                maxHeight: "90vh",
                                objectFit: "contain",
                            }}
                        />
                    ) : (
                        <div style={{ color: "#cbd5e1", textAlign: "center", padding: "24px" }}>
                            <div style={{ fontSize: "18px", fontWeight: 700 }}>
                                {photo.formats.join(" + ") || "PHOTO"}
                            </div>
                            <p style={{ color: "#94a3b8", fontSize: "13px" }}>
                                Preview not available for this format or state.
                            </p>
                        </div>
                    )}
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
                            <div style={{ ...monoStyle, fontSize: "11.5px", color: "#64748b", marginTop: "3px", overflowWrap: "anywhere" }}>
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

                    <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                        <StatusBadge value={photo.status} />
                        {photo.formats.map((f) => (
                            <StatusBadge key={f} value="excluded" label={f} />
                        ))}
                        {photo.has_gps && <StatusBadge value="exif" label="GPS" />}
                        <a
                            href={`#/database/photos/${photo.id}`}
                            onClick={onClose}
                            style={{
                                color: "#1d4ed8",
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
                        <dt style={{ color: "#64748b" }}>Captured</dt>
                        <dd style={{ margin: 0 }}>
                            {photo.captured_at ? formatTimestamp(photo.captured_at) : "—"}
                        </dd>
                        <dt style={{ color: "#64748b" }}>Camera</dt>
                        <dd style={{ margin: 0 }}>
                            {photo.camera_model ?? photo.camera_make ?? "—"}
                        </dd>
                        {photo.lens_model && (
                            <>
                                <dt style={{ color: "#64748b" }}>Lens</dt>
                                <dd style={{ margin: 0 }}>{photo.lens_model}</dd>
                            </>
                        )}
                        {photo.width && photo.height && (
                            <>
                                <dt style={{ color: "#64748b" }}>Dimensions</dt>
                                <dd style={{ margin: 0, ...monoStyle }}>
                                    {photo.width}×{photo.height}
                                </dd>
                            </>
                        )}
                        {photo.has_gps &&
                            photo.gps_latitude !== null &&
                            photo.gps_longitude !== null && (
                                <>
                                    <dt style={{ color: "#64748b" }}>GPS</dt>
                                    <dd style={{ margin: 0, ...monoStyle }}>
                                        {photo.gps_latitude.toFixed(5)},{" "}
                                        {photo.gps_longitude.toFixed(5)}
                                    </dd>
                                </>
                            )}
                    </dl>

                    {actionError && (
                        <div style={{ color: "#b91c1c", fontSize: "12px" }}>
                            {actionError}
                        </div>
                    )}

                    {/* Tags */}
                    <div style={{ borderTop: "1px solid #e2e8f0", paddingTop: "10px" }}>
                        <strong style={{ fontSize: "12px", color: "#475569" }}>Tags</strong>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", margin: "6px 0" }}>
                            {photo.tags.length === 0 && (
                                <span style={{ color: "#94a3b8", fontSize: "12px" }}>None</span>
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
                                        background: "#eff6ff",
                                        border: "1px solid #bfdbfe",
                                        color: "#1d4ed8",
                                        fontSize: "11.5px",
                                        fontWeight: 600,
                                    }}
                                >
                                    #{tag}
                                    {photo.manual_tags.includes(tag) && (
                                        <button
                                            type="button"
                                            onClick={() =>
                                                void removePhotoTag(photo.id, tag).then(onChanged)
                                            }
                                            style={{
                                                border: "none",
                                                background: "transparent",
                                                color: "#1d4ed8",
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
                        <form onSubmit={(e) => void handleAddTag(e)} style={{ display: "flex", gap: "6px" }}>
                            <input
                                type="text"
                                placeholder="Add tag…"
                                value={newTag}
                                onChange={(e) => setNewTag(e.target.value)}
                                style={{ ...inputStyle, padding: "5px 8px", flex: 1, fontSize: "12px" }}
                            />
                            <button type="submit" style={{ ...buttonStyle, padding: "5px 10px", fontSize: "12px" }}>
                                Add
                            </button>
                        </form>
                    </div>

                    {/* People */}
                    <div style={{ borderTop: "1px solid #e2e8f0", paddingTop: "10px" }}>
                        <strong style={{ fontSize: "12px", color: "#475569" }}>People</strong>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", margin: "6px 0" }}>
                            {photo.people.length === 0 && (
                                <span style={{ color: "#94a3b8", fontSize: "12px" }}>None</span>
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
                                        background: "#f5f3ff",
                                        border: "1px solid #ddd6fe",
                                        color: "#6d28d9",
                                        fontSize: "11.5px",
                                        fontWeight: 600,
                                    }}
                                >
                                    {person}
                                    <button
                                        type="button"
                                        onClick={() =>
                                            void removePhotoPerson(photo.id, person).then(onChanged)
                                        }
                                        style={{
                                            border: "none",
                                            background: "transparent",
                                            color: "#6d28d9",
                                            cursor: "pointer",
                                            padding: 0,
                                        }}
                                    >
                                        ×
                                    </button>
                                </span>
                            ))}
                        </div>
                        <form onSubmit={(e) => void handleAddPerson(e)} style={{ display: "flex", gap: "6px" }}>
                            <input
                                type="text"
                                placeholder="Add person…"
                                value={newPerson}
                                onChange={(e) => setNewPerson(e.target.value)}
                                style={{ ...inputStyle, padding: "5px 8px", flex: 1, fontSize: "12px" }}
                            />
                            <button type="submit" style={{ ...buttonStyle, padding: "5px 10px", fontSize: "12px" }}>
                                Add
                            </button>
                        </form>
                    </div>

                    {/* Collections */}
                    <div style={{ borderTop: "1px solid #e2e8f0", paddingTop: "10px" }}>
                        <strong style={{ fontSize: "12px", color: "#475569" }}>Collections</strong>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", margin: "6px 0" }}>
                            {photo.collections.length === 0 && (
                                <span style={{ color: "#94a3b8", fontSize: "12px" }}>Not in any collection</span>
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
                                        background: "#ecfdf5",
                                        border: "1px solid #a7f3d0",
                                        color: "#047857",
                                        fontSize: "11.5px",
                                        fontWeight: 600,
                                    }}
                                >
                                    {c.name}
                                    <button
                                        type="button"
                                        onClick={() =>
                                            void removePhotoFromCollection(c.id, photo.id).then(
                                                onChanged,
                                            )
                                        }
                                        style={{
                                            border: "none",
                                            background: "transparent",
                                            color: "#047857",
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
                                    onChange={(e) => setTargetColId(e.target.value)}
                                    style={{ ...inputStyle, padding: "5px 8px", flex: 1, fontSize: "12px" }}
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
                                    style={{ ...buttonStyle, padding: "5px 10px", fontSize: "12px" }}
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
