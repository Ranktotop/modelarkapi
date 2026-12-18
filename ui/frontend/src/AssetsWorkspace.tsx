import { useCallback, useEffect, useMemo, useState } from "react";
import { api, referencePreviewUrl } from "./api";
import type { AssetRef } from "./AssetLibrary";
import { Icon } from "./icons";
import type { Reference } from "./types";

type AssetItem = {
  id: string;
  type: "element" | "voice";
  name?: string;
  status: string;
};

type AssetsWorkspaceProps = {
  references: Reference[];
  selectedAssets: AssetRef[];
  onAttachAsset: (asset: AssetRef) => void;
  onRemoveReference: (ref: Reference) => void;
  onUseReferenceInVideo: () => void;
};

export function AssetsWorkspace({
  references,
  selectedAssets,
  onAttachAsset,
  onRemoveReference,
  onUseReferenceInVideo,
}: AssetsWorkspaceProps) {
  const [section, setSection] = useState<"all" | "element" | "voice" | "uploads">("all");
  const [scope, setScope] = useState<"custom" | "preset">("custom");
  const [query, setQuery] = useState("");
  const [elements, setElements] = useState<AssetItem[]>([]);
  const [voices, setVoices] = useState<AssetItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [elResp, voResp] = await Promise.allSettled([
        api<{ data: AssetItem[] }>(`/api/assets?type=element&scope=${scope}`),
        api<{ data: AssetItem[] }>(`/api/assets?type=voice&scope=${scope}`),
      ]);
      if (elResp.status === "fulfilled") setElements(elResp.value.data);
      if (voResp.status === "fulfilled") setVoices(voResp.value.data);
      if (elResp.status === "rejected" && voResp.status === "rejected") {
        setError("Kling-Assets sind aktuell nicht verfügbar.");
      }
    } finally {
      setLoading(false);
    }
  }, [scope]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const filteredAssets = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list: AssetItem[] = [];
    if (section === "all" || section === "element") list.push(...elements);
    if (section === "all" || section === "voice") list.push(...voices);
    return list.filter(item => !q || (item.name || item.id).toLowerCase().includes(q));
  }, [elements, query, section, voices]);

  const filteredRefs = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (section !== "all" && section !== "uploads") return [];
    return references.filter(item => !q || (item.filename || item.id).toLowerCase().includes(q));
  }, [query, references, section]);

  return (
    <div className="hf-assets-layout">
      <aside className="hf-assets-sidebar">
        <div className="hf-assets-nav">
          <button
            type="button"
            className={`hf-assets-nav-item ${section === "all" ? "active" : ""}`}
            onClick={() => setSection("all")}
          >
            <Icon name="folder" />
            <span className="nav-label-full">Alle Assets</span>
            <span className="nav-label-short">Alle</span>
            <em>{elements.length + voices.length + references.length}</em>
          </button>
          <button
            type="button"
            className={`hf-assets-nav-item ${section === "element" ? "active" : ""}`}
            onClick={() => setSection("element")}
          >
            <Icon name="spark" />
            <span>Elements</span>
            <em>{elements.length}</em>
          </button>
          <button
            type="button"
            className={`hf-assets-nav-item ${section === "voice" ? "active" : ""}`}
            onClick={() => setSection("voice")}
          >
            <Icon name="audio" />
            <span>Voices</span>
            <em>{voices.length}</em>
          </button>
          <div className="hf-assets-divider" />
          <div className="hf-assets-section-label">Session</div>
          <button
            type="button"
            className={`hf-assets-nav-item ${section === "uploads" ? "active" : ""}`}
            onClick={() => setSection("uploads")}
          >
            <Icon name="upload" />
            <span>Uploads</span>
            <em>{references.length}</em>
          </button>
        </div>
      </aside>

      <section className="hf-assets-main">
        <div className="hf-assets-header">
          <div>
            <h1>Assets</h1>
            <p>Kling Elements, Voices und deine temporären Session-Uploads an einem Ort.</p>
          </div>
          <div className="hf-assets-toolbar">
            <div className="hf-search-box">
              <Icon name="search" />
              <input
                value={query}
                onChange={event => setQuery(event.target.value)}
                placeholder="Assets durchsuchen …"
              />
            </div>
            <div className="hf-segmented compact">
              <button type="button" className={scope === "custom" ? "active" : ""} onClick={() => setScope("custom")}>
                Eigene
              </button>
              <button type="button" className={scope === "preset" ? "active" : ""} onClick={() => setScope("preset")}>
                Vorlagen
              </button>
            </div>
            <button type="button" className="hf-outline-btn" onClick={() => void loadAll()} disabled={loading}>
              <Icon name="refresh" />
              Aktualisieren
            </button>
          </div>
        </div>

        {error && <div className="hf-error-banner">{error}</div>}

        {filteredRefs.length > 0 && (
          <div className="hf-assets-block">
            <h2>Aktive Uploads ({filteredRefs.length})</h2>
            <div className="hf-assets-grid">
              {filteredRefs.map(ref => (
                <div className="hf-asset-card" key={ref.id}>
                  <div className="hf-asset-thumb">
                    {ref.kind === "image" ? (
                      <img src={referencePreviewUrl(ref)} alt={ref.filename || "Upload"} />
                    ) : (
                      <div className="hf-asset-thumb-icon">
                        <Icon name={ref.kind === "video" ? "video" : "audio"} />
                      </div>
                    )}
                  </div>
                  <div className="hf-asset-card-body">
                    <strong title={ref.filename || ref.id}>{ref.filename || ref.id}</strong>
                    <span>{ref.kind.toUpperCase()} · Temporärer Upload</span>
                  </div>
                  <div className="hf-asset-card-actions">
                    <button type="button" className="hf-btn ghost sm" onClick={onUseReferenceInVideo}>
                      Im Video-Studio
                    </button>
                    <button
                      type="button"
                      className="hf-icon-btn sm danger"
                      onClick={() => onRemoveReference(ref)}
                      title="Upload entfernen"
                    >
                      <Icon name="trash" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="hf-assets-block">
          <h2>Kling Bibliothek ({filteredAssets.length})</h2>
          {filteredAssets.length > 0 ? (
            <div className="hf-assets-grid">
              {filteredAssets.map(asset => {
                const chosen = selectedAssets.some(item => item.asset_id === asset.id);
                const ready = asset.status === "ready";
                return (
                  <div className={`hf-asset-card ${chosen ? "active" : ""}`} key={asset.id}>
                    <div className="hf-asset-thumb">
                      <div className="hf-asset-thumb-icon">
                        <Icon name={asset.type === "voice" ? "audio" : "spark"} />
                      </div>
                    </div>
                    <div className="hf-asset-card-body">
                      <strong title={asset.id}>{asset.name || asset.id}</strong>
                      <span>
                        {asset.type === "voice" ? "Voice" : "Element"} · {ready ? "bereit" : asset.status}
                      </span>
                    </div>
                    <div className="hf-asset-card-actions">
                      <button
                        type="button"
                        className={`hf-btn sm ${chosen ? "lime" : "ghost"}`}
                        disabled={!ready}
                        onClick={() => onAttachAsset({ asset_id: asset.id, type: asset.type, name: asset.name })}
                      >
                        {chosen ? "Ausgewählt" : "Für Video wählen"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="hf-assets-empty">
              <Icon name="folder" />
              <p>Keine Assets in dieser Ansicht gefunden.</p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
