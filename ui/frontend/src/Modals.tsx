import { useRef, useState } from "react";
import type { JSX } from "react";
import { billingParty, jobSourceRoute, providerLabel } from "./capabilities";
import { Icon } from "./icons";
import {
  formatCostSummary,
  formatEur,
  formatUsd,
  sourceBadgeLabel,
} from "./pricing";
import type { CostEstimate } from "./pricing";
import type { Job, MediaKind, ModelCapabilities, PricingFx, StudioConfig } from "./types";

const ROLE_LABELS: Record<string, string> = {
  first_frame: "Startbild",
  last_frame: "Endbild",
  reference_image: "Referenzbild",
  reference_video: "Referenzvideo",
  reference_audio: "Referenzaudio",
};

const KIND_LABELS: Record<MediaKind, string> = {
  image: "Bild",
  video: "Video",
  audio: "Audio",
};

export function formatMoment(value?: number) {
  return value ? new Date(value * 1000).toLocaleString("de-DE") : "—";
}

export function StatusPill({ status }: { status: string }) {
  const labels: Record<string, string> = {
    queued: "Wartet",
    in_progress: "Rendert",
    completed: "Fertig",
    failed: "Fehler",
  };
  return (
    <span className={`hf-status ${status}`}>
      <i />
      {labels[status] || status}
    </span>
  );
}

export function LitellmModal({ yaml, onClose }: { yaml: string; onClose: () => void }) {
  const text = useRef<HTMLTextAreaElement>(null);
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(yaml);
    } catch {
      text.current?.select();
      document.execCommand("copy");
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="hf-modal-backdrop" onMouseDown={onClose}>
      <div
        className="hf-modal wide"
        role="dialog"
        aria-modal="true"
        aria-label="LiteLLM-Export"
        onMouseDown={event => event.stopPropagation()}
      >
        <div className="hf-modal-head">
          <div>
            <span className="hf-modal-eyebrow">LITELLM-EXPORT</span>
            <h2>model_list für LiteLLM</h2>
          </div>
          <button type="button" className="hf-icon-btn" onClick={onClose} aria-label="Schließen">
            <Icon name="close" />
          </button>
        </div>
        <textarea
          ref={text}
          className="hf-yaml-area"
          readOnly
          spellCheck={false}
          value={yaml}
          onFocus={event => event.currentTarget.select()}
        />
        <div className="hf-modal-actions">
          <button type="button" className="hf-btn ghost" onClick={onClose}>
            Schließen
          </button>
          <button type="button" className="hf-btn lime" onClick={copy}>
            <Icon name={copied ? "check" : "copy"} />
            {copied ? "Kopiert" : "YAML kopieren"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Lightweight safe Markdown block renderer for Prompt Guides (no innerHTML). */
export function MarkdownView({ markdown }: { markdown: string }) {
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  const blocks: JSX.Element[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (line.startsWith("```")) {
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      i++;
      blocks.push(<pre key={blocks.length} className="md-code">{codeLines.join("\n")}</pre>);
      continue;
    }
    if (!line.trim() || line.trim() === "---") {
      i++;
      continue;
    }
    if (line.startsWith("### ")) {
      blocks.push(<h4 key={blocks.length}>{line.slice(4)}</h4>);
      i++;
      continue;
    }
    if (line.startsWith("## ")) {
      blocks.push(<h3 key={blocks.length}>{line.slice(3)}</h3>);
      i++;
      continue;
    }
    if (line.startsWith("# ")) {
      blocks.push(<h2 key={blocks.length}>{line.slice(2)}</h2>);
      i++;
      continue;
    }
    if (line.startsWith("> ")) {
      const quote: string[] = [];
      while (i < lines.length && lines[i].startsWith("> ")) {
        quote.push(lines[i].slice(2));
        i++;
      }
      blocks.push(<blockquote key={blocks.length}>{quote.join(" ")}</blockquote>);
      continue;
    }
    if (line.startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        const cells = lines[i].split("|").slice(1, -1).map(c => c.trim());
        if (!cells.every(c => /^:?-{2,}:?$/.test(c))) rows.push(cells);
        i++;
      }
      if (rows.length) {
        const [head, ...body] = rows;
        blocks.push(
          <div key={blocks.length} className="md-table-wrap">
            <table>
              <thead>
                <tr>{head.map((cell, idx) => <th key={idx}>{cell}</th>)}</tr>
              </thead>
              <tbody>
                {body.map((row, rIdx) => (
                  <tr key={rIdx}>{row.map((cell, cIdx) => <td key={cIdx}>{cell}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>,
        );
      }
      continue;
    }
    if (/^(\*|-|\d+\.)\s+/.test(line.trim())) {
      const items: string[] = [];
      while (i < lines.length && /^(\*|-|\d+\.)\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^(\*|-|\d+\.)\s+/, ""));
        i++;
      }
      blocks.push(
        <ul key={blocks.length}>
          {items.map((item, idx) => <li key={idx}>{item}</li>)}
        </ul>,
      );
      continue;
    }
    blocks.push(<p key={blocks.length}>{line}</p>);
    i++;
  }

  return <div className="md-view">{blocks}</div>;
}

export function GuideModal({
  guide,
  onClose,
}: {
  guide: { title: string; markdown: string };
  onClose: () => void;
}) {
  return (
    <div className="hf-modal-backdrop" onMouseDown={onClose}>
      <div
        className="hf-modal wide"
        role="dialog"
        aria-modal="true"
        aria-label={guide.title}
        onMouseDown={event => event.stopPropagation()}
      >
        <div className="hf-modal-head">
          <div>
            <span className="hf-modal-eyebrow">PROMPT GUIDE</span>
            <h2>{guide.title}</h2>
          </div>
          <button type="button" className="hf-icon-btn" onClick={onClose} aria-label="Schließen">
            <Icon name="close" />
          </button>
        </div>
        <div className="hf-modal-scroll">
          <MarkdownView markdown={guide.markdown} />
        </div>
      </div>
    </div>
  );
}

export function ConfirmModal({
  title = "Generierung jetzt starten?",
  capabilities,
  specs,
  estimate,
  fx,
  onCancel,
  onConfirm,
}: {
  title?: string;
  capabilities: ModelCapabilities | undefined;
  specs: string[];
  estimate?: CostEstimate | null;
  fx?: PricingFx | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <div className="hf-modal-backdrop" onMouseDown={onCancel}>
      <div
        className="hf-modal confirm"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onMouseDown={event => event.stopPropagation()}
      >
        <div className="hf-confirm-badge">
          <Icon name="spark" />
        </div>
        <span className="hf-modal-eyebrow">KOSTENPFLICHTIGER AUFRUF</span>
        <h2>{title}</h2>
        <p className="hf-modal-copy">
          Dieser Auftrag verursacht Nutzungskosten bei <strong>{billingParty(capabilities)}</strong>.
        </p>
        <div className="hf-confirm-specs">
          {specs.filter(Boolean).map((spec, index) => (
            <span key={`${spec}-${index}`} className="hf-spec-chip large">{spec}</span>
          ))}
        </div>
        {estimate ? (
          <div className="hf-confirm-cost-card">
            <div className="hf-confirm-cost-head">
              <div>
                <span className="hf-confirm-cost-label">Geschätzte Kosten</span>
                <strong className="hf-confirm-cost-value">
                  {formatCostSummary(estimate, fx)}
                </strong>
              </div>
              <span
                className={`hf-pricing-source source-${estimate.source}`}
                title={
                  estimate.updatedAt
                    ? `Stand: ${new Date(estimate.updatedAt).toLocaleString("de-DE")}`
                    : "Katalog-Richtpreis"
                }
              >
                {sourceBadgeLabel(estimate.source)}
              </span>
            </div>
            {estimate.breakdown.length > 0 && (
              <div className="hf-confirm-cost-breakdown">
                {estimate.breakdown.map((row, idx) => (
                  <div className="hf-confirm-cost-row" key={`${row.label}-${idx}`}>
                    <span>
                      {row.label}
                      <small>{row.detail}</small>
                    </span>
                    <strong>
                      {row.usd !== null
                        ? row.maxUsd && Math.abs(row.maxUsd - row.usd) > 0.0005
                          ? `${formatUsd(row.usd)}–${formatUsd(row.maxUsd)}`
                          : formatUsd(row.usd)
                        : "—"}
                    </strong>
                  </div>
                ))}
              </div>
            )}
            {estimate.caveats.length > 0 && (
              <ul className="hf-confirm-cost-caveats">
                {estimate.caveats.map((note, idx) => (
                  <li key={idx}>{note}</li>
                ))}
              </ul>
            )}
            <p className="hf-confirm-cost-disclaimer">
              Unverbindliche Schätzung
              {fx ? ` (1 USD ≈ ${formatEur(1, fx)})` : ""} · maßgeblich ist die Abrechnung beim Anbieter.
            </p>
          </div>
        ) : (
          <div className="hf-confirm-cost-card empty">
            <p className="hf-confirm-cost-disclaimer">
              Für dieses Modell ist derzeit kein Richtpreis hinterlegt.
            </p>
          </div>
        )}
        <div className="hf-modal-actions">
          <button type="button" className="hf-btn ghost" onClick={onCancel}>
            Abbrechen
          </button>
          <button type="button" className="hf-btn lime" onClick={onConfirm}>
            <Icon name="spark" />
            Kostenpflichtig starten
          </button>
        </div>
      </div>
    </div>
  );
}

function DetailRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="hf-detail-row">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

export function JobDetailsModal({
  job,
  config,
  modeLabels,
  onClose,
}: {
  job: Job;
  config: StudioConfig;
  modeLabels: Record<string, string>;
  onClose: () => void;
}) {
  const request = job.request || {};
  const provider = job.provider || { id: job.id, status: job.status };
  const modelId = request.model || job.model;
  const modelLabel = config.models.find(option => option.id === modelId)?.label || modelId || "Unbekannt";
  const modeId = request.ui_mode || job.mode;
  const caps = config.models.find(option => option.id === modelId)?.capabilities;
  const duration = request.duration ?? (typeof request.seconds === "number" ? request.seconds : undefined);
  const source = jobSourceRoute(job);
  const sourceLabel =
    source.route === "fal"
      ? source.fallbackFrom
        ? `fal.ai (Auto-Fallback von ${source.fallbackFrom})`
        : "fal.ai (Gateway)"
      : "Direkt";
  const failed = provider.status === "failed";
  const errorMessage = provider.error?.message
    || (failed ? "Der Anbieter hat keine Fehlermeldung mitgeliefert." : "");
  const references = (request.reference_urls || []).map((item, index) => {
    const hint = request.ui_references?.[index];
    const kind = (hint?.kind || item.media_type || "image") as MediaKind;
    return {
      name: hint?.filename || `${KIND_LABELS[kind] || kind} ${index + 1}`,
      kind,
      role: item.role ? ROLE_LABELS[item.role] || item.role : KIND_LABELS[kind] || kind,
      realHuman: Boolean(item.real_human ?? hint?.real_human),
    };
  });

  return (
    <div className="hf-modal-backdrop" onMouseDown={onClose}>
      <div
        className="hf-modal wide"
        role="dialog"
        aria-modal="true"
        aria-label="Job-Details"
        onMouseDown={event => event.stopPropagation()}
      >
        <div className="hf-modal-head">
          <div>
            <span className="hf-modal-eyebrow">JOB DETAILS</span>
            <div className="hf-details-title-row">
              <h2>{modeLabels[String(modeId)] || String(modeId)}</h2>
              <StatusPill status={provider.status} />
            </div>
          </div>
          <button type="button" className="hf-icon-btn" onClick={onClose} aria-label="Schließen">
            <Icon name="close" />
          </button>
        </div>

        <div className="hf-modal-scroll">
          {errorMessage && (
            <div className="hf-error-banner">
              <strong>Fehlermeldung</strong>
              <p>{errorMessage}</p>
              {provider.error?.code && <code>{provider.error.code}</code>}
            </div>
          )}

          <div className="hf-detail-section">
            <h3>Konfiguration</h3>
            <div className="hf-detail-grid">
              <DetailRow label="Anbieter" value={providerLabel(caps)} />
              <DetailRow label="Quelle" value={sourceLabel} />
              <DetailRow label="Modell" value={`${modelLabel} / ${source.label}`} />
              {typeof request.task === "string" && <DetailRow label="Task" value={request.task} />}
              {caps?.backend && (
                <DetailRow
                  label="Backend"
                  value={
                    caps.backend === "fal"
                      ? "fal.ai (Gateway)"
                      : caps.backend === "vertex"
                        ? "Vertex AI"
                        : "Gemini API"
                  }
                />
              )}
              <DetailRow label="Workflow" value={modeLabels[String(modeId)] || String(modeId)} />
              {job.modality !== "image" && (
                <DetailRow
                  label="Dauer"
                  value={duration === undefined || duration === -1 ? "Automatisch" : `${duration} Sekunden`}
                />
              )}
              <DetailRow label="Auflösung" value={request.resolution || "—"} />
              <DetailRow label="Format" value={String(request.ratio || request.aspect_ratio || "—")} />
              <DetailRow label="Datei" value={String(request.output_format || (job.modality === "image" ? "png" : "mp4")).toUpperCase()} />
              {request.draft_task_id ? <DetailRow label="Draft-Quelle" value={String(request.draft_task_id)} /> : null}
              {request.generate_audio !== undefined && (
                <DetailRow label="Audio" value={request.generate_audio ? "An" : "Aus"} />
              )}
              {request.watermark !== undefined && (
                <DetailRow label="Wasserzeichen" value={request.watermark ? "An" : "Aus"} />
              )}
            </div>
          </div>

          <div className="hf-detail-section">
            <h3>Prompt</h3>
            <p className="hf-detail-prompt">{request.prompt || job.prompt || "Ohne Prompt"}</p>
          </div>

          <div className="hf-detail-section">
            <h3>Referenzen ({references.length + (request.input_reference_task_id ? 1 : 0)})</h3>
            {request.input_reference_task_id && (
              <div className="hf-detail-ref">
                <Icon name="play" />
                <div>
                  <strong>Letztes Frame aus vorherigem Job</strong>
                  <span>{request.input_reference_task_id}</span>
                </div>
              </div>
            )}
            {references.map((item, index) => (
              <div className="hf-detail-ref" key={`${item.name}-${index}`}>
                <Icon name={item.kind === "video" ? "video" : item.kind === "audio" ? "audio" : "image"} />
                <div>
                  <strong>{item.name}</strong>
                  <span>
                    {item.role}
                    {item.realHuman ? " · reale Person" : ""}
                  </span>
                </div>
              </div>
            ))}
            {!references.length && !request.input_reference_task_id && (
              <p className="hf-muted-note">Ohne Referenzen generiert.</p>
            )}
          </div>

          <div className="hf-detail-section">
            <h3>Verlauf</h3>
            <div className="hf-detail-grid">
              <DetailRow label="Erstellt" value={formatMoment(job.created_at)} />
              <DetailRow label="Aktualisiert" value={formatMoment(job.updated_at)} />
              <DetailRow label="Läuft ab" value={formatMoment(job.expires_at)} />
              <DetailRow label="Status" value={provider.provider_status || provider.status} />
            </div>
            <code className="hf-detail-id">{job.id}</code>
          </div>

          <details className="hf-raw-details">
            <summary>Rohdaten (JSON)</summary>
            <pre>{JSON.stringify({ request, provider }, null, 2)}</pre>
          </details>
        </div>

        <div className="hf-modal-actions">
          <button type="button" className="hf-btn ghost" onClick={onClose}>
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}
