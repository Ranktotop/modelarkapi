import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { groupModels, modelSummaryBadges, providerLabel, providerOf, routeLabel } from "./capabilities";
import { Icon, ProviderMark } from "./icons";
import { formatModelPickerRate } from "./pricing";
import type { PricingFx, StudioModel } from "./types";

type ModelPickerProps = {
  models: StudioModel[];
  selectedId: string;
  onSelect: (modelId: string) => void;
  variant?: "card" | "pill";
  disabled?: boolean;
  onOpenGuide?: () => void;
  hasGuide?: boolean;
  fx?: PricingFx | null;
};

export function ModelPicker({
  models,
  selectedId,
  onSelect,
  variant = "card",
  disabled = false,
  onOpenGuide,
  hasGuide = false,
  fx,
}: ModelPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [providerFilter, setProviderFilter] = useState<string>("all");
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(max-width: 900px)").matches
      : false,
  );
  const [desktopPos, setDesktopPos] = useState<{ top: number; left: number } | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 900px)");
    const onChange = (event: MediaQueryListEvent) => setIsMobile(event.matches);
    setIsMobile(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const selected = models.find(item => item.id === selectedId);
  const groups = useMemo(() => groupModels(models), [models]);

  const filteredGroups = useMemo(() => {
    const q = query.trim().toLowerCase();
    return groups
      .filter(group => providerFilter === "all" || group.provider === providerFilter)
      .map(group => ({
        ...group,
        models: group.models.filter(item =>
          !q
          || item.label.toLowerCase().includes(q)
          || item.id.toLowerCase().includes(q)
          || group.label.toLowerCase().includes(q),
        ),
      }))
      .filter(group => group.models.length > 0);
  }, [groups, providerFilter, query]);

  useEffect(() => {
    if (!open) return;
    const updatePosition = () => {
      if (isMobile || variant !== "card" || !containerRef.current || typeof window === "undefined") {
        setDesktopPos(null);
        return;
      }
      const rect = containerRef.current.getBoundingClientRect();
      const popoverWidth = Math.min(490, window.innerWidth - 32);
      const popoverMaxH = Math.min(560, window.innerHeight - 100);
      const left = Math.max(16, Math.min(rect.right + 14, window.innerWidth - popoverWidth - 16));
      const top = Math.max(72, Math.min(rect.top, window.innerHeight - popoverMaxH - 16));
      setDesktopPos({ top, left });
    };
    updatePosition();
    const focusTimer = !isMobile
      ? window.setTimeout(() => searchRef.current?.focus(), 20)
      : undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    const onClickOutside = (event: MouseEvent) => {
      const target = event.target as Node;
      const inContainer = containerRef.current?.contains(target) ?? false;
      const inPopover = popoverRef.current?.contains(target) ?? false;
      if (!inContainer && !inPopover) {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onClickOutside);
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      if (focusTimer !== undefined) window.clearTimeout(focusTimer);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onClickOutside);
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [open, isMobile, variant]);

  const selectedProvider = providerOf(selected?.capabilities);
  const selectedBadges = modelSummaryBadges(selected?.capabilities);

  function choose(id: string) {
    onSelect(id);
    setOpen(false);
    setQuery("");
  }

  return (
    <div className={`model-picker-root variant-${variant}`} ref={containerRef}>
      {variant === "card" ? (
        <div className="hf-model-card-wrap">
          <button
            type="button"
            className={`hf-model-card ${open ? "open" : ""}`}
            onClick={() => !disabled && setOpen(v => !v)}
            disabled={disabled}
            aria-expanded={open}
            aria-haspopup="dialog"
          >
            <ProviderMark provider={selectedProvider} />
            <div className="hf-model-card-meta">
              <span className="hf-model-eyebrow">
                Modell · {providerLabel(selected?.capabilities)}
                {selected?.routing?.default_route && selected.routing.default_route !== "direct"
                  ? ` · via ${routeLabel(selected.routing.default_route)}`
                  : ""}
              </span>
              <strong className="hf-model-name">
                {selected?.label || "Kein Modell verfügbar"}
              </strong>
              {(selectedBadges.status.length > 0 || selectedBadges.specs.length > 0) && (
                <div className="hf-badge-row">
                  {selectedBadges.status.map(tag => (
                    <span key={tag} className={`hf-badge status-${tag.toLowerCase()}`}>{tag}</span>
                  ))}
                  {selectedBadges.specs.slice(0, 3).map(spec => (
                    <span key={spec} className="hf-spec-chip">{spec}</span>
                  ))}
                </div>
              )}
            </div>
            <Icon name="chevronRight" className="hf-chevron" />
          </button>
          {onOpenGuide && (
            <button
              type="button"
              className="hf-guide-icon-btn"
              onClick={onOpenGuide}
              disabled={!hasGuide}
              title={hasGuide ? "Prompt Guide für dieses Modell öffnen" : "Kein Prompt Guide verfügbar"}
              aria-label="Prompt Guide öffnen"
            >
              <Icon name="book" />
            </button>
          )}
        </div>
      ) : (
        <button
          type="button"
          className={`hf-dock-pill model-pill ${open ? "open" : ""}`}
          onClick={() => !disabled && setOpen(v => !v)}
          disabled={disabled}
          aria-expanded={open}
          aria-haspopup="dialog"
        >
          <ProviderMark provider={selectedProvider} />
          <span>{selected?.label || "Kein Bildmodell"}</span>
          <Icon name="chevronRight" className="pill-chevron" />
        </button>
      )}

      {open && (() => {
        const popoverContent = (
          <>
            <div
              className="hf-popover-backdrop"
              aria-hidden="true"
              onClick={() => setOpen(false)}
            />
            <div
              ref={popoverRef}
              className={`hf-model-popover variant-${variant}`}
              style={!isMobile && variant === "card" && desktopPos ? desktopPos : undefined}
              role="dialog"
              aria-label="Modell auswählen"
            >
              <div className="hf-sheet-mobile-head">
                <span className="hf-sheet-handle" aria-hidden="true" />
                <div className="hf-sheet-title-row">
                  <strong>Modell auswählen</strong>
                  <button
                    type="button"
                    className="hf-icon-btn sm"
                    onClick={() => setOpen(false)}
                    aria-label="Schließen"
                  >
                    <Icon name="close" />
                  </button>
                </div>
              </div>
              <div className="hf-popover-search">
                <Icon name="search" />
                <input
                  ref={searchRef}
                  value={query}
                  onChange={event => setQuery(event.target.value)}
                  placeholder="Modell oder Anbieter suchen …"
                  aria-label="Modell suchen"
                />
                {query && (
                  <button type="button" className="hf-clear-btn" onClick={() => setQuery("")} aria-label="Suche leeren">
                    <Icon name="close" />
                  </button>
                )}
              </div>

              {groups.length > 1 && (
                <div className="hf-provider-tabs" role="tablist">
                  <button
                    type="button"
                    className={`hf-provider-tab ${providerFilter === "all" ? "active" : ""}`}
                    onClick={() => setProviderFilter("all")}
                  >
                    Alle ({models.length})
                  </button>
                  {groups.map(group => (
                    <button
                      type="button"
                      key={group.provider}
                      className={`hf-provider-tab ${providerFilter === group.provider ? "active" : ""}`}
                      onClick={() => setProviderFilter(group.provider)}
                    >
                      {group.label}
                    </button>
                  ))}
                </div>
              )}

              <div className="hf-popover-list">
                {filteredGroups.map(group => (
                  <div className="hf-popover-group" key={group.provider}>
                    <div className="hf-popover-group-title">{group.label}</div>
                    {group.models.map(option => {
                      const active = option.id === selectedId;
                      const badges = modelSummaryBadges(option.capabilities);
                      const priceBadge = formatModelPickerRate(option.pricing, fx);
                      return (
                        <button
                          type="button"
                          key={option.id}
                          className={`hf-model-option ${active ? "active" : ""}`}
                          onClick={() => choose(option.id)}
                        >
                          <ProviderMark provider={group.provider} />
                          <div className="hf-model-option-body">
                            <div className="hf-model-option-top">
                              <strong>{option.label}</strong>
                              {badges.status.map(tag => (
                                <span key={tag} className={`hf-badge status-${tag.toLowerCase()}`}>{tag}</span>
                              ))}
                              {option.virtual && <span className="hf-badge status-tool">TOOL</span>}
                              {option.routing && option.routing.available_routes.length > 1 ? (
                                <span
                                  className="hf-badge status-gateway"
                                  title="Direkt & Gateway verfügbar"
                                >
                                  {option.routing.available_routes.map(routeLabel).join(" · ")}
                                </span>
                              ) : option.routing?.default_route && option.routing.default_route !== "direct" ? (
                                <span
                                  className="hf-badge status-gateway"
                                  title={`Läuft über ${routeLabel(option.routing.default_route)}`}
                                >
                                  via {routeLabel(option.routing.default_route)}
                                </span>
                              ) : null}
                              {priceBadge && (
                                <span className="hf-model-price-chip" title={priceBadge.title}>
                                  {priceBadge.chip}
                                </span>
                              )}
                            </div>
                            {badges.specs.length > 0 && (
                              <div className="hf-badge-row">
                                {badges.specs.map(spec => (
                                  <span key={spec} className="hf-spec-chip">{spec}</span>
                                ))}
                              </div>
                            )}
                          </div>
                          {active && <Icon name="check" className="hf-active-check" />}
                        </button>
                      );
                    })}
                  </div>
                ))}
                {!filteredGroups.length && (
                  <div className="hf-popover-empty">Kein Modell für „{query}“ gefunden.</div>
                )}
              </div>
            </div>
          </>
        );
        return typeof document !== "undefined"
          ? createPortal(popoverContent, document.body)
          : popoverContent;
      })()}
    </div>
  );
}
