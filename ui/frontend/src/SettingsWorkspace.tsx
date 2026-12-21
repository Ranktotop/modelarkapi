import { FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { Icon, ProviderMark } from "./icons";
import { formatMoment } from "./Modals";
import type {
  AdminUser,
  RetentionSettings,
  SessionUser,
  VaultProviderEntry,
  VaultToken,
} from "./types";

type SettingsWorkspaceProps = {
  user: SessionUser | null;
  onConfigChanged: () => Promise<void>;
};

type SettingsTab = "providers" | "tokens" | "account";

type TestResult = {
  status: "valid" | "invalid" | "unreachable" | "disabled";
  message: string;
};

export function SettingsWorkspace({ user, onConfigChanged }: SettingsWorkspaceProps) {
  const isAdmin = user?.role === "admin";
  const [tab, setTab] = useState<SettingsTab>("providers");
  const [providers, setProviders] = useState<VaultProviderEntry[]>([]);
  const [tokens, setTokens] = useState<VaultToken[]>([]);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [publicBaseUrl, setPublicBaseUrl] = useState("");
  const [vaultKeySource, setVaultKeySource] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Provider editing state
  const [editingProvider, setEditingProvider] = useState<string | null>(null);
  const [draftFields, setDraftFields] = useState<Record<string, string>>({});
  const [savingProvider, setSavingProvider] = useState<string | null>(null);
  const [testingProvider, setTestingProvider] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, TestResult>>({});

  // Token creation state
  const [tokenName, setTokenName] = useState("");
  const [scopeRest, setScopeRest] = useState(true);
  const [scopeMcp, setScopeMcp] = useState(true);
  const [expiryDays, setExpiryDays] = useState<string>("90");
  const [creatingToken, setCreatingToken] = useState(false);
  const [revealedToken, setRevealedToken] = useState<VaultToken | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Own password change state
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [changingPassword, setChangingPassword] = useState(false);

  // Admin user creation state
  const [newUsername, setNewUsername] = useState("");
  const [newUserPassword, setNewUserPassword] = useState("");
  const [newUserRole, setNewUserRole] = useState<"user" | "admin">("user");
  const [newUserEnvFallback, setNewUserEnvFallback] = useState(false);
  const [creatingUser, setCreatingUser] = useState(false);

  // Admin retention settings state
  const [retention, setRetention] = useState<RetentionSettings | null>(null);
  const [mediaRetentionInput, setMediaRetentionInput] = useState("24");
  const [refRetentionInput, setRefRetentionInput] = useState("24");
  const [savingRetention, setSavingRetention] = useState(false);

  // Per-user proxy gateway fallback setting
  const [autoGatewayFallback, setAutoGatewayFallback] = useState(true);
  const [savingRouting, setSavingRouting] = useState(false);

  const loadAll = useCallback(async () => {
    setError("");
    setLoading(true);
    try {
      const [meRes, provRes, tokRes, routingRes] = await Promise.all([
        api<{ user: SessionUser; vault_key_source: string; public_base_url: string }>("/api/settings/me"),
        api<{ data: VaultProviderEntry[] }>("/api/settings/providers"),
        api<{ data: VaultToken[] }>("/api/settings/tokens"),
        api<{ auto_gateway_fallback: boolean }>("/api/settings/routing").catch(() => ({
          auto_gateway_fallback: true,
        })),
      ]);
      setVaultKeySource(meRes.vault_key_source || "");
      setPublicBaseUrl(meRes.public_base_url || "");
      setProviders(provRes.data || []);
      setTokens(tokRes.data || []);
      setAutoGatewayFallback(Boolean(routingRes.auto_gateway_fallback));
      if (isAdmin) {
        const [usersRes, retRes] = await Promise.all([
          api<{ data: AdminUser[] }>("/api/admin/users"),
          api<RetentionSettings>("/api/settings/retention"),
        ]);
        setUsers(usersRes.data || []);
        setRetention(retRes);
        setMediaRetentionInput(String(retRes.media_retention_hours));
        setRefRetentionInput(String(retRes.reference_retention_hours));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Einstellungen konnten nicht geladen werden");
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  function openProviderEditor(entry: VaultProviderEntry) {
    const initial: Record<string, string> = {};
    for (const f of entry.fields) {
      initial[f.name] = f.secret ? "" : f.value || f.default || "";
    }
    setDraftFields(initial);
    setEditingProvider(entry.id);
    setError("");
    setNotice("");
  }

  async function saveProvider(event: FormEvent, providerId: string) {
    event.preventDefault();
    setSavingProvider(providerId);
    setError("");
    setNotice("");
    try {
      const updated = await api<VaultProviderEntry>(`/api/settings/providers/${encodeURIComponent(providerId)}`, {
        method: "PUT",
        body: JSON.stringify({ fields: draftFields }),
      });
      setProviders(curr => curr.map(item => (item.id === providerId ? updated : item)));
      setEditingProvider(null);
      setNotice(`${updated.label}-Zugangsdaten verschlüsselt gespeichert. Modelle werden aktualisiert …`);
      await onConfigChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Speichern fehlgeschlagen");
    } finally {
      setSavingProvider(null);
    }
  }

  async function toggleAutoGatewayFallback(nextValue: boolean) {
    setSavingRouting(true);
    setError("");
    setNotice("");
    try {
      const updated = await api<{ auto_gateway_fallback: boolean }>("/api/settings/routing", {
        method: "PUT",
        body: JSON.stringify({ auto_gateway_fallback: nextValue }),
      });
      setAutoGatewayFallback(Boolean(updated.auto_gateway_fallback));
      setNotice(
        updated.auto_gateway_fallback
          ? "Automatischer Proxy-Fallback aktiviert: Bei Quota- oder Zugangs-Fehlern wird automatisch auf das Gateway ausgewichen."
          : "Automatischer Proxy-Fallback deaktiviert.",
      );
      await onConfigChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Einstellung konnte nicht gespeichert werden");
    } finally {
      setSavingRouting(false);
    }
  }

  async function removeProvider(entry: VaultProviderEntry) {
    setError("");
    setNotice("");
    try {
      await api(`/api/settings/providers/${encodeURIComponent(entry.id)}`, { method: "DELETE" });
      const provRes = await api<{ data: VaultProviderEntry[] }>("/api/settings/providers");
      setProviders(provRes.data || []);
      setTestResults(curr => {
        const next = { ...curr };
        delete next[entry.id];
        return next;
      });
      if (editingProvider === entry.id) setEditingProvider(null);
      setNotice(`Gespeicherte Zugangsdaten für ${entry.label} entfernt.`);
      await onConfigChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Löschen fehlgeschlagen");
    }
  }

  async function testProvider(entry: VaultProviderEntry) {
    setTestingProvider(entry.id);
    setError("");
    try {
      const res = await api<TestResult>(`/api/settings/providers/${encodeURIComponent(entry.id)}/test`, {
        method: "POST",
      });
      setTestResults(curr => ({ ...curr, [entry.id]: res }));
    } catch (err) {
      setTestResults(curr => ({
        ...curr,
        [entry.id]: {
          status: "invalid",
          message: err instanceof Error ? err.message : "Verbindungstest fehlgeschlagen",
        },
      }));
    } finally {
      setTestingProvider(null);
    }
  }

  async function createToken(event: FormEvent) {
    event.preventDefault();
    const scopes = [scopeRest ? "rest" : "", scopeMcp ? "mcp" : ""].filter(Boolean);
    if (!scopes.length) {
      setError("Bitte wähle mindestens einen Scope (REST oder MCP).");
      return;
    }
    setCreatingToken(true);
    setError("");
    setNotice("");
    try {
      const created = await api<VaultToken>("/api/settings/tokens", {
        method: "POST",
        body: JSON.stringify({
          name: tokenName.trim(),
          scopes,
          expires_in_days: expiryDays ? Number(expiryDays) : null,
        }),
      });
      setRevealedToken(created);
      setTokenName("");
      setTokens(curr => [created, ...curr]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Token konnte nicht erstellt werden");
    } finally {
      setCreatingToken(false);
    }
  }

  async function revokeToken(tokenId: string) {
    setError("");
    try {
      await api(`/api/settings/tokens/${encodeURIComponent(tokenId)}`, { method: "DELETE" });
      setTokens(curr =>
        curr.map(t => (t.id === tokenId ? { ...t, active: false, revoked_at: Math.floor(Date.now() / 1000) } : t)),
      );
      if (revealedToken?.id === tokenId) setRevealedToken(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Token konnte nicht widerrufen werden");
    }
  }

  async function copyText(id: string, value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(id);
      window.setTimeout(() => setCopiedKey(curr => (curr === id ? null : curr)), 1800);
    } catch {
      // Clipboard may require HTTPS
    }
  }

  async function handlePasswordChange(event: FormEvent) {
    event.preventDefault();
    setChangingPassword(true);
    setError("");
    setNotice("");
    try {
      await api("/api/settings/password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setNotice("Passwort erfolgreich geändert.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Passwort konnte nicht geändert werden");
    } finally {
      setChangingPassword(false);
    }
  }

  async function handleCreateUser(event: FormEvent) {
    event.preventDefault();
    setCreatingUser(true);
    setError("");
    setNotice("");
    try {
      const created = await api<AdminUser>("/api/admin/users", {
        method: "POST",
        body: JSON.stringify({
          username: newUsername.trim(),
          password: newUserPassword,
          role: newUserRole,
          allow_env_fallback: newUserEnvFallback,
        }),
      });
      setUsers(curr => [...curr, { ...created, provider_count: 0, token_count: 0 }]);
      setNewUsername("");
      setNewUserPassword("");
      setNewUserRole("user");
      setNewUserEnvFallback(false);
      setNotice(`Benutzer „${created.username}“ angelegt.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Benutzer konnte nicht angelegt werden");
    } finally {
      setCreatingUser(false);
    }
  }

  async function patchUser(target: AdminUser, patch: Record<string, unknown>) {
    setError("");
    setNotice("");
    try {
      const updated = await api<AdminUser>(`/api/admin/users/${encodeURIComponent(target.id)}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      setUsers(curr => curr.map(u => (u.id === target.id ? { ...u, ...updated } : u)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Benutzer konnte nicht aktualisiert werden");
    }
  }

  async function deleteUser(target: AdminUser) {
    if (!window.confirm(`Benutzer „${target.username}“ inklusive seiner gespeicherten Keys & Tokens wirklich löschen?`)) {
      return;
    }
    setError("");
    try {
      await api(`/api/admin/users/${encodeURIComponent(target.id)}`, { method: "DELETE" });
      setUsers(curr => curr.filter(u => u.id !== target.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Benutzer konnte nicht gelöscht werden");
    }
  }

  function formatHoursHint(raw: string): string {
    const val = Number(raw);
    if (!Number.isFinite(val) || val < 1) return "";
    if (val < 24) return `${val} Std.`;
    if (val % 24 === 0) {
      const days = val / 24;
      return days === 1 ? "1 Tag" : `${days} Tage`;
    }
    return `${(val / 24).toFixed(1).replace(".", ",")} Tage`;
  }

  async function saveRetention(event: FormEvent) {
    event.preventDefault();
    setSavingRetention(true);
    setError("");
    setNotice("");
    try {
      const mediaHours = Number(mediaRetentionInput);
      const refHours = Number(refRetentionInput);
      const updated = await api<RetentionSettings>("/api/admin/settings/retention", {
        method: "PUT",
        body: JSON.stringify({
          media_retention_hours: Number.isFinite(mediaHours) ? Math.round(mediaHours) : null,
          reference_retention_hours: Number.isFinite(refHours) ? Math.round(refHours) : null,
        }),
      });
      setRetention(updated);
      setMediaRetentionInput(String(updated.media_retention_hours));
      setRefRetentionInput(String(updated.reference_retention_hours));
      setNotice(
        `Aufbewahrungsdauer gespeichert (Medien: ${formatHoursHint(String(updated.media_retention_hours))}, Uploads: ${formatHoursHint(String(updated.reference_retention_hours))}).`,
      );
      await onConfigChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Aufbewahrungsdauer konnte nicht gespeichert werden");
    } finally {
      setSavingRetention(false);
    }
  }

  async function resetRetentionToEnv() {
    setSavingRetention(true);
    setError("");
    setNotice("");
    try {
      const updated = await api<RetentionSettings>("/api/admin/settings/retention", {
        method: "PUT",
        body: JSON.stringify({
          media_retention_hours: null,
          reference_retention_hours: null,
        }),
      });
      setRetention(updated);
      setMediaRetentionInput(String(updated.media_retention_hours));
      setRefRetentionInput(String(updated.reference_retention_hours));
      setNotice("Aufbewahrungsdauer auf Server-ENV-Standard zurückgesetzt.");
      await onConfigChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Zurücksetzen fehlgeschlagen");
    } finally {
      setSavingRetention(false);
    }
  }

  const apiBase = (publicBaseUrl || "https://modelark.marcmeese.de").replace(/\/+$/, "");
  const sampleToken = revealedToken?.token || "msk_DEIN_PERSOENLICHER_KEY";
  const mcpSnippet = JSON.stringify(
    {
      mcpServers: {
        "ai-studio": {
          url: `${apiBase}/mcp`,
          headers: { Authorization: `Bearer ${sampleToken}` },
        },
      },
    },
    null,
    2,
  );
  const restSnippet = `curl ${apiBase}/v1/models \\\n  -H "Authorization: Bearer ${sampleToken}"`;

  return (
    <div className="hf-settings-layout">
      <aside className="hf-assets-sidebar hf-settings-sidebar">
        <div className="hf-assets-sidebar-head">
          <strong>Einstellungen</strong>
          <span>{user?.username || "Konto"}</span>
        </div>
        <button
          type="button"
          className={`hf-assets-nav-item ${tab === "providers" ? "active" : ""}`}
          onClick={() => setTab("providers")}
        >
          <Icon name="shield" />
          <span className="nav-label-full">Provider-Keys</span>
          <span className="nav-label-short">Provider</span>
          <em>{providers.filter(p => p.configured).length}/{providers.length || 6}</em>
        </button>
        <button
          type="button"
          className={`hf-assets-nav-item ${tab === "tokens" ? "active" : ""}`}
          onClick={() => setTab("tokens")}
        >
          <Icon name="key" />
          <span className="nav-label-full">REST &amp; MCP Keys</span>
          <span className="nav-label-short">REST / MCP</span>
          <em>{tokens.filter(t => t.active).length}</em>
        </button>
        <button
          type="button"
          className={`hf-assets-nav-item ${tab === "account" ? "active" : ""}`}
          onClick={() => setTab("account")}
        >
          <Icon name="users" />
          <span className="nav-label-full">{isAdmin ? "Benutzer & Konto" : "Passwort"}</span>
          <span className="nav-label-short">{isAdmin ? "Konto" : "Passwort"}</span>
          {isAdmin && <em>{users.length}</em>}
        </button>
      </aside>

      <section className="hf-settings-content">
        {error && <div className="hf-error-banner">{error}</div>}
        {notice && <div className="hf-notice-banner">{notice}</div>}

        {loading ? (
          <div className="hf-settings-loading">
            <div className="hf-spinner" />
            <span>Vault wird geladen …</span>
          </div>
        ) : (
          <>
            {tab === "providers" && (() => {
              const directProviders = providers.filter(entry => entry.kind !== "gateway");
              const gatewayProviders = providers.filter(entry => entry.kind === "gateway");

              const renderProviderCard = (entry: VaultProviderEntry) => {
                const editing = editingProvider === entry.id;
                const testRes = testResults[entry.id];
                return (
                  <article
                    className={`hf-provider-card source-${entry.source}`}
                    key={entry.id}
                  >
                    <div className="hf-provider-card-top">
                      <ProviderMark provider={entry.id} />
                      <div className="hf-provider-card-title">
                        <div className="hf-provider-name-row">
                          <strong>{entry.label}</strong>
                          <span className={`hf-source-pill source-${entry.source}`}>
                            {entry.source === "user"
                              ? "Eigener Key"
                              : entry.source === "env"
                                ? "Server-ENV"
                                : "Nicht aktiv"}
                          </span>
                        </div>
                        <p>{entry.description}</p>
                        <div className="hf-badge-row">
                          {entry.kind === "gateway" && (
                            <span className="hf-badge status-gateway">GATEWAY</span>
                          )}
                          {entry.modalities.map(mod => (
                            <span className="hf-spec-chip" key={mod}>
                              {mod === "video" ? "Video" : "Bild"}
                            </span>
                          ))}
                          {entry.hint && <span className="hf-spec-chip mono">{entry.hint}</span>}
                        </div>
                      </div>
                    </div>

                    {testRes && (
                      <div className={`hf-test-result status-${testRes.status}`}>
                        <Icon name={testRes.status === "valid" ? "check" : "info"} />
                        <span>{testRes.message}</span>
                      </div>
                    )}

                    {editing ? (
                      <form className="hf-provider-form" onSubmit={e => void saveProvider(e, entry.id)}>
                        {entry.fields.map(field => (
                          <label className="hf-vault-field" key={field.name}>
                            <span>
                              {field.label}
                              {field.secret && field.configured && (
                                <em>Gespeichert ({field.value}) — leer lassen zum Behalten</em>
                              )}
                            </span>
                            {field.options.length > 0 ? (
                              <select
                                value={draftFields[field.name] ?? field.default ?? ""}
                                onChange={e =>
                                  setDraftFields(curr => ({ ...curr, [field.name]: e.target.value }))
                                }
                              >
                                {field.options.map(opt => (
                                  <option key={opt} value={opt}>
                                    {opt}
                                  </option>
                                ))}
                              </select>
                            ) : field.multiline ? (
                              <textarea
                                rows={3}
                                value={draftFields[field.name] ?? ""}
                                onChange={e =>
                                  setDraftFields(curr => ({ ...curr, [field.name]: e.target.value }))
                                }
                                placeholder={field.placeholder}
                                autoComplete="off"
                                spellCheck={false}
                              />
                            ) : (
                              <input
                                type={field.secret ? "password" : "text"}
                                value={draftFields[field.name] ?? ""}
                                onChange={e =>
                                  setDraftFields(curr => ({ ...curr, [field.name]: e.target.value }))
                                }
                                placeholder={
                                  field.secret && field.configured
                                    ? "Neuen Key eingeben (oder leer lassen)"
                                    : field.placeholder
                                }
                                autoComplete="off"
                                spellCheck={false}
                              />
                            )}
                          </label>
                        ))}
                        <div className="hf-provider-form-actions">
                          <button
                            type="submit"
                            className="hf-btn lime sm"
                            disabled={savingProvider === entry.id}
                          >
                            <Icon name="check" />
                            {savingProvider === entry.id ? "Speichere …" : "Verschlüsselt speichern"}
                          </button>
                          <button
                            type="button"
                            className="hf-btn ghost sm"
                            onClick={() => setEditingProvider(null)}
                          >
                            Abbrechen
                          </button>
                          {entry.signup_url && (
                            <a
                              href={entry.signup_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="hf-btn sm ghost hf-provider-signup-link"
                              title={`Bei ${entry.label} registrieren`}
                            >
                              Registrieren
                              <Icon name="arrowUpRight" />
                            </a>
                          )}
                        </div>
                      </form>
                    ) : (
                      <div className="hf-provider-card-actions">
                        <button
                          type="button"
                          className="hf-btn sm ghost"
                          onClick={() => openProviderEditor(entry)}
                        >
                          <Icon name="key" />
                          {entry.user_configured ? "Bearbeiten" : "Key hinterlegen"}
                        </button>
                        {entry.configured && (
                          <button
                            type="button"
                            className="hf-btn sm ghost"
                            disabled={testingProvider === entry.id}
                            onClick={() => void testProvider(entry)}
                          >
                            <Icon name="refresh" />
                            {testingProvider === entry.id ? "Prüfe …" : "Verbindung testen"}
                          </button>
                        )}
                        {entry.signup_url && (
                          <a
                            href={entry.signup_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="hf-btn sm ghost hf-provider-signup-link"
                            title={`Bei ${entry.label} registrieren`}
                          >
                            Registrieren
                            <Icon name="arrowUpRight" />
                          </a>
                        )}
                        {entry.user_configured && (
                          <button
                            type="button"
                            className="hf-icon-btn sm danger"
                            title="Eigenen Key löschen"
                            onClick={() => void removeProvider(entry)}
                          >
                            <Icon name="trash" />
                          </button>
                        )}
                      </div>
                    )}
                  </article>
                );
              };

              return (
                <div className="hf-settings-section">
                  <div className="hf-settings-head">
                    <div>
                      <h2>Provider-API-Keys</h2>
                      <p>
                        Alle Keys werden pro Benutzer mit <strong>AES-256-GCM</strong> verschlüsselt gespeichert.
                        Ein Anbieter-Key gilt ohne Redundanz für alle Video- und Bildmodelle dieses Anbieters
                        (z.&nbsp;B. deckt ein Google-Key Veo, Gemini Omni und Nano Banana ab).
                      </p>
                    </div>
                    <span className="hf-vault-pill" title="Verschlüsselungsstatus">
                      <Icon name="lock" />
                      AES-256-GCM
                      {vaultKeySource === "env_master_key" ? " · VAULT_MASTER_KEY" : ""}
                    </span>
                  </div>

                  <div className="hf-provider-grid">
                    {directProviders.map(renderProviderCard)}
                  </div>

                  {gatewayProviders.length > 0 && (
                    <div className="hf-gateway-section">
                      <div className="hf-settings-head">
                        <div>
                          <h3>Proxy-Gateways (Fallback &amp; Routen)</h3>
                          <p>
                            Direkte Anbieter-Keys bleiben immer Standard. Ein Gateway wie <strong>fal.ai</strong>{" "}
                            greift automatisch als Fallback für Modelle ohne direkten Key und lässt sich im Studio
                            bei Bedarf gezielt pro Generierung umschalten.
                          </p>
                        </div>
                      </div>
                      <label className="hf-fallback-toggle-card">
                        <div className="hf-fallback-toggle-copy">
                          <strong>Automatisch auf Proxy zurückfallen</strong>
                          <span>
                            Wenn ein direkter Anbieter wegen leerer Quota, fehlendem Guthaben oder fehlendem
                            Modell-Zugang ablehnt, wird die Anfrage automatisch über ein verfügbares Gateway
                            (z.&nbsp;B. fal.ai) ausgeführt.
                          </span>
                        </div>
                        <input
                          type="checkbox"
                          className="hf-switch-input"
                          checked={autoGatewayFallback}
                          disabled={savingRouting}
                          onChange={e => void toggleAutoGatewayFallback(e.target.checked)}
                        />
                      </label>
                      <div className="hf-provider-grid">
                        {gatewayProviders.map(renderProviderCard)}
                      </div>
                    </div>
                  )}
                </div>
              );
            })()}

            {tab === "tokens" && (
              <div className="hf-settings-section">
                <div className="hf-settings-head">
                  <div>
                    <h2>Persönliche REST- &amp; MCP-Keys</h2>
                    <p>
                      Erzeuge persönliche Access-Tokens (<code>msk_…</code>), um die OpenAI-kompatible REST-API
                      (<code>/v1/*</code>) oder den eingebauten MCP-Server (<code>/mcp</code>) direkt über deine
                      eigenen Provider-Keys anzusprechen.
                    </p>
                  </div>
                </div>

                <form className="hf-token-create-card" onSubmit={e => void createToken(e)}>
                  <div className="hf-token-create-grid">
                    <label className="hf-vault-field">
                      <span>Bezeichnung</span>
                      <input
                        required
                        value={tokenName}
                        onChange={e => setTokenName(e.target.value)}
                        placeholder="z. B. Claude Desktop MCP, LiteLLM, n8n …"
                      />
                    </label>
                    <label className="hf-vault-field">
                      <span>Gültigkeit</span>
                      <select value={expiryDays} onChange={e => setExpiryDays(e.target.value)}>
                        <option value="30">30 Tage</option>
                        <option value="90">90 Tage</option>
                        <option value="365">365 Tage</option>
                        <option value="">Kein Ablauf</option>
                      </select>
                    </label>
                  </div>
                  <div className="hf-token-scopes-row">
                    <label className="hf-checkbox-pill">
                      <input
                        type="checkbox"
                        checked={scopeRest}
                        onChange={e => setScopeRest(e.target.checked)}
                      />
                      <span>REST API (<code>/v1/*</code>)</span>
                    </label>
                    <label className="hf-checkbox-pill">
                      <input
                        type="checkbox"
                        checked={scopeMcp}
                        onChange={e => setScopeMcp(e.target.checked)}
                      />
                      <span>MCP Server (<code>/mcp</code>)</span>
                    </label>
                    <button type="submit" className="hf-btn lime sm" disabled={creatingToken || !tokenName.trim()}>
                      <Icon name="plus" />
                      {creatingToken ? "Erzeuge …" : "Neuen Key erzeugen"}
                    </button>
                  </div>
                </form>

                {revealedToken?.token && (
                  <div className="hf-token-reveal">
                    <div className="hf-token-reveal-head">
                      <strong>Neuer Key erzeugt — bitte jetzt kopieren!</strong>
                      <span>Dieser Schlüssel wird aus Sicherheitsgründen nur ein einziges Mal angezeigt.</span>
                    </div>
                    <div className="hf-token-reveal-row">
                      <code>{revealedToken.token}</code>
                      <button
                        type="button"
                        className="hf-btn lime sm"
                        onClick={() => void copyText("new-token", revealedToken.token || "")}
                      >
                        <Icon name={copiedKey === "new-token" ? "check" : "copy"} />
                        {copiedKey === "new-token" ? "Kopiert" : "Kopieren"}
                      </button>
                    </div>
                  </div>
                )}

                <div className="hf-token-list">
                  {tokens.map(tok => (
                    <div className={`hf-token-row ${tok.active ? "" : "revoked"}`} key={tok.id}>
                      <div className="hf-token-row-main">
                        <div className="hf-token-row-title">
                          <strong>{tok.name}</strong>
                          <code>{tok.token_prefix}••••••••</code>
                          {tok.scopes.map(sc => (
                            <span className="hf-badge status-preview" key={sc}>
                              {sc.toUpperCase()}
                            </span>
                          ))}
                          {!tok.active && <span className="hf-badge status-revoked">WIDERRUFEN</span>}
                        </div>
                        <div className="hf-token-row-meta">
                          <span>Erstellt: {formatMoment(tok.created_at)}</span>
                          <span>·</span>
                          <span>
                            Zuletzt genutzt: {tok.last_used_at ? formatMoment(tok.last_used_at) : "Noch nie"}
                          </span>
                          {tok.expires_at && (
                            <>
                              <span>·</span>
                              <span>Läuft ab: {formatMoment(tok.expires_at)}</span>
                            </>
                          )}
                        </div>
                      </div>
                      {tok.active && (
                        <button
                          type="button"
                          className="hf-btn sm ghost danger-text"
                          onClick={() => void revokeToken(tok.id)}
                        >
                          <Icon name="trash" />
                          Widerrufen
                        </button>
                      )}
                    </div>
                  ))}
                  {!tokens.length && (
                    <div className="hf-empty-inline">
                      Noch keine persönlichen REST-/MCP-Keys angelegt.
                    </div>
                  )}
                </div>

                <div className="hf-snippets-grid">
                  <div className="hf-snippet-card">
                    <div className="hf-snippet-head">
                      <strong>MCP-Client Konfiguration (Streamable HTTP)</strong>
                      <button
                        type="button"
                        className="hf-text-btn"
                        onClick={() => void copyText("mcp-snippet", mcpSnippet)}
                      >
                        <Icon name={copiedKey === "mcp-snippet" ? "check" : "copy"} />
                        {copiedKey === "mcp-snippet" ? "Kopiert" : "Kopieren"}
                      </button>
                    </div>
                    <pre>{mcpSnippet}</pre>
                  </div>
                  <div className="hf-snippet-card">
                    <div className="hf-snippet-head">
                      <strong>REST API (OpenAI-kompatibel)</strong>
                      <button
                        type="button"
                        className="hf-text-btn"
                        onClick={() => void copyText("rest-snippet", restSnippet)}
                      >
                        <Icon name={copiedKey === "rest-snippet" ? "check" : "copy"} />
                        {copiedKey === "rest-snippet" ? "Kopiert" : "Kopieren"}
                      </button>
                    </div>
                    <pre>{restSnippet}</pre>
                  </div>
                </div>
              </div>
            )}

            {tab === "account" && (
              <div className="hf-settings-section">
                <div className="hf-settings-head">
                  <div>
                    <h2>Eigenes Passwort ändern</h2>
                    <p>Angemeldet als <strong>{user?.username}</strong> ({user?.role}).</p>
                  </div>
                </div>

                <form className="hf-token-create-card" onSubmit={e => void handlePasswordChange(e)}>
                  <div className="hf-token-create-grid two">
                    <label className="hf-vault-field">
                      <span>Aktuelles Passwort</span>
                      <input
                        type="password"
                        required
                        value={currentPassword}
                        onChange={e => setCurrentPassword(e.target.value)}
                        autoComplete="current-password"
                      />
                    </label>
                    <label className="hf-vault-field">
                      <span>Neues Passwort (mind. 8 Zeichen)</span>
                      <input
                        type="password"
                        required
                        minLength={8}
                        value={newPassword}
                        onChange={e => setNewPassword(e.target.value)}
                        autoComplete="new-password"
                      />
                    </label>
                  </div>
                  <div>
                    <button type="submit" className="hf-btn lime sm" disabled={changingPassword}>
                      <Icon name="lock" />
                      {changingPassword ? "Speichere …" : "Passwort aktualisieren"}
                    </button>
                  </div>
                </form>

                {isAdmin && (
                  <>
                    {retention && (
                      <>
                        <div className="hf-settings-head" style={{ marginTop: 24 }}>
                          <div>
                            <h2>Speicher &amp; Aufbewahrung (Admin)</h2>
                            <p>
                              Legt fest, wie lange generierte Videos/Bilder und Referenz-Uploads im persistenten
                              Docker-Volume gespeichert bleiben. Ohne eigene Einstellung greift automatisch der
                              Server-ENV-Wert als Fallback.
                            </p>
                          </div>
                          <span
                            className={`hf-source-pill ${
                              retention.media_source === "ui" || retention.reference_source === "ui"
                                ? "source-user"
                                : "source-env"
                            }`}
                          >
                            {retention.media_source === "ui" || retention.reference_source === "ui"
                              ? "UI-Einstellung"
                              : "ENV-Fallback"}
                          </span>
                        </div>

                        <form className="hf-token-create-card" onSubmit={e => void saveRetention(e)}>
                          <div className="hf-token-create-grid two">
                            <div className="hf-retention-field-group">
                              <label className="hf-vault-field">
                                <span>
                                  Generierte Medien (Videos &amp; Bilder)
                                  <em>
                                    {formatHoursHint(mediaRetentionInput)} · ENV: {formatHoursHint(String(retention.media_env_hours))}
                                  </em>
                                </span>
                                <input
                                  type="number"
                                  min={retention.min_hours}
                                  max={retention.max_hours}
                                  required
                                  value={mediaRetentionInput}
                                  onChange={e => setMediaRetentionInput(e.target.value)}
                                  placeholder="Stunden (z. B. 168)"
                                />
                              </label>
                              <div className="hf-preset-row">
                                {[
                                  { label: "24 Std.", hours: 24 },
                                  { label: "7 Tage", hours: 168 },
                                  { label: "30 Tage", hours: 720 },
                                  { label: "90 Tage", hours: 2160 },
                                  { label: "365 Tage", hours: 8760 },
                                ].map(preset => (
                                  <button
                                    key={preset.hours}
                                    type="button"
                                    className={`hf-preset-chip ${Number(mediaRetentionInput) === preset.hours ? "active" : ""}`}
                                    onClick={() => setMediaRetentionInput(String(preset.hours))}
                                  >
                                    {preset.label}
                                  </button>
                                ))}
                              </div>
                            </div>

                            <div className="hf-retention-field-group">
                              <label className="hf-vault-field">
                                <span>
                                  Referenz-Uploads
                                  <em>
                                    {formatHoursHint(refRetentionInput)} · ENV: {formatHoursHint(String(retention.reference_env_hours))}
                                  </em>
                                </span>
                                <input
                                  type="number"
                                  min={retention.min_hours}
                                  max={retention.max_hours}
                                  required
                                  value={refRetentionInput}
                                  onChange={e => setRefRetentionInput(e.target.value)}
                                  placeholder="Stunden (z. B. 24)"
                                />
                              </label>
                              <div className="hf-preset-row">
                                {[
                                  { label: "24 Std.", hours: 24 },
                                  { label: "7 Tage", hours: 168 },
                                  { label: "30 Tage", hours: 720 },
                                ].map(preset => (
                                  <button
                                    key={preset.hours}
                                    type="button"
                                    className={`hf-preset-chip ${Number(refRetentionInput) === preset.hours ? "active" : ""}`}
                                    onClick={() => setRefRetentionInput(String(preset.hours))}
                                  >
                                    {preset.label}
                                  </button>
                                ))}
                              </div>
                            </div>
                          </div>

                          <div className="hf-token-scopes-row">
                            <span className="hf-muted-note">
                              Gilt sofort auch für bestehende Einträge (1–8760 Std.).
                            </span>
                            <div className="hf-provider-form-actions">
                              {(retention.media_source === "ui" || retention.reference_source === "ui") && (
                                <button
                                  type="button"
                                  className="hf-btn ghost sm"
                                  disabled={savingRetention}
                                  onClick={() => void resetRetentionToEnv()}
                                >
                                  ENV-Standard nutzen
                                </button>
                              )}
                              <button type="submit" className="hf-btn lime sm" disabled={savingRetention}>
                                <Icon name="check" />
                                {savingRetention ? "Speichere …" : "Speichern"}
                              </button>
                            </div>
                          </div>
                        </form>
                      </>
                    )}

                    <div className="hf-settings-head" style={{ marginTop: 24 }}>
                      <div>
                        <h2>Benutzerverwaltung (Admin)</h2>
                        <p>
                          Neue Benutzer bekommen standardmäßig <strong>keinen</strong> Zugriff auf deine
                          Server-ENV-Keys — sie generieren ausschließlich über ihre eigenen hinterlegten API-Keys.
                        </p>
                      </div>
                    </div>

                    <form className="hf-token-create-card" onSubmit={e => void handleCreateUser(e)}>
                      <div className="hf-token-create-grid three">
                        <label className="hf-vault-field">
                          <span>Benutzername</span>
                          <input
                            required
                            minLength={2}
                            value={newUsername}
                            onChange={e => setNewUsername(e.target.value)}
                            placeholder="z. B. anna"
                          />
                        </label>
                        <label className="hf-vault-field">
                          <span>Start-Passwort (mind. 8 Zeichen)</span>
                          <input
                            type="password"
                            required
                            minLength={8}
                            value={newUserPassword}
                            onChange={e => setNewUserPassword(e.target.value)}
                            placeholder="Mindestens 8 Zeichen"
                          />
                        </label>
                        <label className="hf-vault-field">
                          <span>Rolle</span>
                          <select
                            value={newUserRole}
                            onChange={e => setNewUserRole(e.target.value as "user" | "admin")}
                          >
                            <option value="user">Benutzer (eigene Keys)</option>
                            <option value="admin">Admin</option>
                          </select>
                        </label>
                      </div>
                      <div className="hf-token-scopes-row">
                        <label className="hf-checkbox-pill">
                          <input
                            type="checkbox"
                            checked={newUserEnvFallback}
                            onChange={e => setNewUserEnvFallback(e.target.checked)}
                          />
                          <span>Server-ENV-Keys mitnutzen (Achtung: nutzt deine Server-Kontingente)</span>
                        </label>
                        <button type="submit" className="hf-btn lime sm" disabled={creatingUser}>
                          <Icon name="plus" />
                          {creatingUser ? "Lege an …" : "Benutzer anlegen"}
                        </button>
                      </div>
                    </form>

                    <div className="hf-token-list">
                      {users.map(u => (
                        <div className={`hf-token-row ${u.active ? "" : "revoked"}`} key={u.id}>
                          <div className="hf-token-row-main">
                            <div className="hf-token-row-title">
                              <strong>{u.username}</strong>
                              <span className={`hf-badge ${u.role === "admin" ? "status-draft" : "status-preview"}`}>
                                {u.role.toUpperCase()}
                              </span>
                              {u.allow_env_fallback ? (
                                <span className="hf-spec-chip">ENV-Fallback AN</span>
                              ) : (
                                <span className="hf-spec-chip">Eigene Keys (kostenisoliert)</span>
                              )}
                              {!u.active && <span className="hf-badge status-revoked">DEAKTIVIERT</span>}
                            </div>
                            <div className="hf-token-row-meta">
                              <span>{u.provider_count ?? 0} Provider-Keys</span>
                              <span>·</span>
                              <span>{u.token_count ?? 0} aktive Tokens</span>
                              <span>·</span>
                              <span>Erstellt: {formatMoment(u.created_at)}</span>
                            </div>
                          </div>
                          <div className="hf-user-row-actions">
                            <button
                              type="button"
                              className="hf-btn sm ghost"
                              onClick={() => void patchUser(u, { allow_env_fallback: !u.allow_env_fallback })}
                            >
                              {u.allow_env_fallback ? "ENV-Fallback aus" : "ENV-Fallback an"}
                            </button>
                            {u.id !== user?.id && (
                              <>
                                <button
                                  type="button"
                                  className="hf-btn sm ghost"
                                  onClick={() => void patchUser(u, { active: !u.active })}
                                >
                                  {u.active ? "Deaktivieren" : "Aktivieren"}
                                </button>
                                <button
                                  type="button"
                                  className="hf-icon-btn sm danger"
                                  title="Benutzer löschen"
                                  onClick={() => void deleteUser(u)}
                                >
                                  <Icon name="trash" />
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
