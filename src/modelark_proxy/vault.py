"""Encrypted per-user provider credential vault, multi-user store, and REST/MCP API tokens.

All provider secrets are encrypted at rest with AES-256-GCM (random 12-byte nonce
and per-(user_id, provider) associated data so ciphertexts cannot be swapped).
Personal access tokens (`msk_...`) are stored only as SHA-256 hashes; the raw
token is returned exactly once upon creation.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import Settings

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "msk_"
VALID_SCOPES = ("rest", "mcp")
VALID_ROLES = ("admin", "user")
RETENTION_MIN_HOURS = 1
RETENTION_MAX_HOURS = 8760
_SETTING_MEDIA_RETENTION_HOURS = "media_retention_hours"
_SETTING_REFERENCE_RETENTION_HOURS = "reference_retention_hours"
_SETTING_AUTO_GATEWAY_FALLBACK = "auto_gateway_fallback"


@dataclass(frozen=True)
class ProviderFieldSpec:
    name: str
    label: str
    secret: bool = True
    required: bool = False
    multiline: bool = False
    placeholder: str = ""
    default: str = ""
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    description: str
    modalities: tuple[str, ...]
    fields: tuple[ProviderFieldSpec, ...]
    signup_url: str = ""
    kind: str = "direct"


PROVIDER_SPECS: dict[str, ProviderSpec] = {
    "modelark": ProviderSpec(
        id="modelark",
        label="BytePlus ModelArk",
        description="Ein Zugang für Seedance (Video) und Seedream (Bild).",
        modalities=("video", "image"),
        signup_url="https://console.byteplus.com/auth/signup/",
        fields=(
            ProviderFieldSpec(
                name="ark_api_key",
                label="ARK API Key",
                secret=True,
                required=True,
                placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
            ),
            ProviderFieldSpec(
                name="byteplus_access_key_id",
                label="BytePlus Access Key ID (optional)",
                secret=True,
                placeholder="Für Model-Discovery & Real-Human-Assets",
            ),
            ProviderFieldSpec(
                name="byteplus_secret_access_key",
                label="BytePlus Secret Access Key (optional)",
                secret=True,
                placeholder="Für Model-Discovery & Real-Human-Assets",
            ),
            ProviderFieldSpec(
                name="byteplus_asset_group_id",
                label="BytePlus Asset Group ID (optional)",
                secret=False,
                placeholder="ag-...",
            ),
        ),
    ),
    "google": ProviderSpec(
        id="google",
        label="Google Gemini & Vertex AI",
        description="Ein Zugang für Veo 3.1, Gemini Omni und Nano Banana (Bild).",
        modalities=("video", "image"),
        signup_url="https://aistudio.google.com/apikey",
        fields=(
            ProviderFieldSpec(
                name="gemini_api_key",
                label="Gemini API Key (AI Studio)",
                secret=True,
                placeholder="AIza...",
            ),
            ProviderFieldSpec(
                name="vertex_project",
                label="Vertex Project ID (optional)",
                secret=False,
                placeholder="mein-gcp-projekt",
            ),
            ProviderFieldSpec(
                name="google_service_account_json",
                label="Vertex Service-Account JSON (optional)",
                secret=True,
                multiline=True,
                placeholder='{"type": "service_account", "project_id": "..."}',
            ),
            ProviderFieldSpec(
                name="google_veo_backend",
                label="Veo Backend",
                secret=False,
                default="auto",
                options=("auto", "gemini", "vertex"),
            ),
            ProviderFieldSpec(
                name="google_veo_location",
                label="Vertex Veo Region",
                secret=False,
                default="us-central1",
                placeholder="us-central1",
            ),
            ProviderFieldSpec(
                name="google_omni_backend",
                label="Omni Backend",
                secret=False,
                default="auto",
                options=("auto", "gemini", "vertex", "both"),
            ),
            ProviderFieldSpec(
                name="google_omni_location",
                label="Vertex Omni Region",
                secret=False,
                default="global",
                placeholder="global",
            ),
        ),
    ),
    "kling": ProviderSpec(
        id="kling",
        label="Kling AI",
        description="Ein Zugang für Kling Video (inkl. 4.5 Preview & Tools) und Kling Image.",
        modalities=("video", "image"),
        signup_url="https://kling.ai/dev",
        fields=(
            ProviderFieldSpec(
                name="kling_api_key",
                label="Kling API Key",
                secret=True,
                required=True,
                placeholder="sk-...",
            ),
            ProviderFieldSpec(
                name="kling_base_url",
                label="Base URL",
                secret=False,
                default="https://api-singapore.klingai.com",
                placeholder="https://api-singapore.klingai.com",
            ),
        ),
    ),
    "alibaba": ProviderSpec(
        id="alibaba",
        label="Alibaba Cloud Model Studio",
        description="Direkter Zugang für HappyWan & HappyWan Prime.",
        modalities=("video",),
        signup_url="https://account.alibabacloud.com/register/intl_register.htm",
        fields=(
            ProviderFieldSpec(
                name="alibaba_api_key",
                label="Alibaba API Key",
                secret=True,
                required=True,
                placeholder="sk-...",
            ),
            ProviderFieldSpec(
                name="alibaba_workspace_id",
                label="Workspace ID",
                secret=False,
                required=True,
                placeholder="ws-...",
            ),
            ProviderFieldSpec(
                name="alibaba_region",
                label="Region",
                secret=False,
                default="eu-central-1",
                options=("eu-central-1", "ap-southeast-1", "us-east-1"),
            ),
        ),
    ),
    "meta": ProviderSpec(
        id="meta",
        label="Meta AI",
        description="Ein Zugang für Muse Video 2 und Muse Image 2.",
        modalities=("video", "image"),
        signup_url="https://dev.meta.ai/",
        fields=(
            ProviderFieldSpec(
                name="meta_api_key",
                label="Meta API Key",
                secret=True,
                required=True,
                placeholder="meta-...",
            ),
            ProviderFieldSpec(
                name="meta_base_url",
                label="Base URL",
                secret=False,
                default="https://api.meta.ai/v1",
                placeholder="https://api.meta.ai/v1",
            ),
        ),
    ),
    "openai": ProviderSpec(
        id="openai",
        label="OpenAI",
        description="Ein Zugang für GPT Image 2.6 (Bild) und KI-Prompt-Optimierung (gpt-6-luna).",
        modalities=("image",),
        signup_url="https://platform.openai.com/signup",
        fields=(
            ProviderFieldSpec(
                name="openai_api_key",
                label="OpenAI API Key",
                secret=True,
                required=True,
                placeholder="sk-proj-...",
            ),
            ProviderFieldSpec(
                name="openai_base_url",
                label="Base URL",
                secret=False,
                default="https://api.openai.com/v1",
                placeholder="https://api.openai.com/v1",
            ),
        ),
    ),
    "fal": ProviderSpec(
        id="fal",
        label="fal.ai (Gateway)",
        description="Proxy-Gateway für Kling Video (inkl. 4.5 Preview, 3.0, Omni, 2.6, 2.5 Turbo) und Kling Image – aktiv als Fallback ohne direkten Key oder gezielt wählbar.",
        modalities=("video", "image"),
        signup_url="https://fal.ai/dashboard/keys",
        kind="gateway",
        fields=(
            ProviderFieldSpec(
                name="fal_api_key",
                label="fal.ai API Key",
                secret=True,
                required=True,
                placeholder="key_id:key_secret",
            ),
        ),
    ),
}

PROVIDER_ORDER: tuple[str, ...] = (
    "modelark",
    "google",
    "kling",
    "alibaba",
    "meta",
    "openai",
    "fal",
)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32
    )
    return (
        "scrypt$16384$8$1$"
        f"{base64.urlsafe_b64encode(salt).decode('ascii')}$"
        f"{base64.urlsafe_b64encode(derived).decode('ascii')}"
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n_str, r_str, p_str, salt_b64, hash_b64 = stored.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_b64)
        expected = base64.urlsafe_b64decode(hash_b64)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


def mask_secret(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return ""
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return "JSON hinterlegt"
    if len(cleaned) <= 6:
        return "••••"
    return f"••••{cleaned[-4:]}"


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _derive_master_key(settings: Settings, db_path: Path) -> tuple[bytes, str]:
    if settings.vault_master_key.strip():
        digest = hashlib.sha256(
            b"modelark-vault-master-v1:" + settings.vault_master_key.strip().encode("utf-8")
        ).digest()
        return digest, "env_master_key"
    if settings.proxy_api_key and settings.proxy_api_key.strip():
        digest = hashlib.sha256(
            b"modelark-vault-derived-v1:" + settings.proxy_api_key.strip().encode("utf-8")
        ).digest()
        return digest, "derived_from_proxy_key"
    key_file = db_path.parent / ".vault-master.key"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        raw = key_file.read_bytes().strip()
        if len(raw) >= 32:
            return hashlib.sha256(b"modelark-vault-file-v1:" + raw).digest(), "key_file"
    raw = secrets.token_bytes(32)
    key_file.write_bytes(raw)
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return hashlib.sha256(b"modelark-vault-file-v1:" + raw).digest(), "key_file"


class VaultError(ValueError):
    """Domain error raised for invalid vault operations."""

    def __init__(self, message: str, status: int = 400, code: str = "vault_error") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class VaultStore:
    """SQLite-backed multi-user, encrypted provider-credential, and API-token store."""

    def __init__(self, settings: Settings) -> None:
        self.base_settings = settings
        self.db_path = settings.resolved_vault_db
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        key_bytes, self.key_source = _derive_master_key(settings, self.db_path)
        self._aes = AESGCM(key_bytes)
        self.lock = RLock()
        self.connection = sqlite3.connect(self.db_path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        with self.lock, self.connection:
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    active INTEGER NOT NULL DEFAULT 1,
                    allow_env_fallback INTEGER NOT NULL DEFAULT 0,
                    auto_gateway_fallback INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS provider_credentials (
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    ciphertext BLOB NOT NULL,
                    nonce BLOB NOT NULL,
                    key_version INTEGER NOT NULL DEFAULT 1,
                    hint TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (user_id, provider),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS api_tokens (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    token_prefix TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    scopes_json TEXT NOT NULL,
                    expires_at INTEGER,
                    last_used_at INTEGER,
                    revoked_at INTEGER,
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS system_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                """
            )
            user_cols = {
                str(r["name"])
                for r in self.connection.execute("PRAGMA table_info(users)").fetchall()
            }
            if "auto_gateway_fallback" not in user_cols:
                self.connection.execute(
                    "ALTER TABLE users ADD COLUMN auto_gateway_fallback INTEGER NOT NULL DEFAULT 1"
                )
        if self.key_source != "env_master_key":
            logger.info(
                "Vault initialized using %s (set VAULT_MASTER_KEY for a dedicated encryption key)",
                self.key_source,
            )

    def close(self) -> None:
        with self.lock:
            self.connection.close()

    # --- Encryption helpers -------------------------------------------------

    def _encrypt(self, user_id: str, provider: str, data: dict[str, str]) -> tuple[bytes, bytes]:
        nonce = os.urandom(12)
        aad = f"{user_id}:{provider}:v1".encode("utf-8")
        plaintext = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ciphertext = self._aes.encrypt(nonce, plaintext, aad)
        return ciphertext, nonce

    def _decrypt(self, user_id: str, provider: str, ciphertext: bytes, nonce: bytes) -> dict[str, str]:
        aad = f"{user_id}:{provider}:v1".encode("utf-8")
        plaintext = self._aes.decrypt(nonce, ciphertext, aad)
        parsed = json.loads(plaintext.decode("utf-8"))
        return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}

    # --- Users --------------------------------------------------------------

    @staticmethod
    def _serialize_user(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "active": bool(row["active"]),
            "allow_env_fallback": bool(row["allow_env_fallback"]),
            "auto_gateway_fallback": bool(row["auto_gateway_fallback"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def bootstrap_admin(self, username: str, password: str) -> dict[str, Any]:
        """Ensure the initial ENV admin exists without overwriting password changes."""
        cleaned = username.strip()
        if not cleaned or not password:
            raise VaultError("Username and password are required", 400)
        now = int(time.time())
        with self.lock, self.connection:
            existing = self.connection.execute(
                "SELECT * FROM users WHERE username = ?", (cleaned,)
            ).fetchone()
            if existing is not None:
                return self._serialize_user(existing)
            # Only grant allow_env_fallback=1 automatically to the very first admin.
            user_id = f"usr_{uuid.uuid4().hex[:12]}"
            self.connection.execute(
                """
                INSERT INTO users (id, username, password_hash, role, active, allow_env_fallback, created_at, updated_at)
                VALUES (?, ?, ?, 'admin', 1, 1, ?, ?)
                """,
                (user_id, cleaned, hash_password(password), now, now),
            )
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            assert row is not None
            return self._serialize_user(row)

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        cleaned = username.strip()
        if not cleaned or not password:
            return None
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM users WHERE username = ?", (cleaned,)
            ).fetchone()
        if row is None or not row["active"]:
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        return self._serialize_user(row)

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return self._serialize_user(row) if row is not None else None

    def list_users(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT u.*,
                       (SELECT COUNT(*) FROM provider_credentials p WHERE p.user_id = u.id) AS provider_count,
                       (SELECT COUNT(*) FROM api_tokens t WHERE t.user_id = u.id AND t.revoked_at IS NULL) AS token_count
                FROM users u
                ORDER BY u.created_at ASC
                """
            ).fetchall()
        result = []
        for row in rows:
            item = self._serialize_user(row)
            item["provider_count"] = int(row["provider_count"])
            item["token_count"] = int(row["token_count"])
            result.append(item)
        return result

    def create_user(
        self,
        username: str,
        password: str,
        *,
        role: str = "user",
        allow_env_fallback: bool = False,
    ) -> dict[str, Any]:
        cleaned = username.strip()
        if len(cleaned) < 2 or len(cleaned) > 64:
            raise VaultError("Benutzername muss zwischen 2 und 64 Zeichen lang sein", 400)
        if len(password) < 8:
            raise VaultError("Passwort muss mindestens 8 Zeichen lang sein", 400)
        if role not in VALID_ROLES:
            raise VaultError("Ungültige Rolle (erlaubt: admin, user)", 400)
        now = int(time.time())
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        with self.lock, self.connection:
            try:
                self.connection.execute(
                    """
                    INSERT INTO users (id, username, password_hash, role, active, allow_env_fallback, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        user_id,
                        cleaned,
                        hash_password(password),
                        role,
                        1 if allow_env_fallback else 0,
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise VaultError("Benutzername existiert bereits", 409, "username_exists") from exc
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            assert row is not None
            return self._serialize_user(row)

    def update_user(
        self,
        user_id: str,
        *,
        role: str | None = None,
        active: bool | None = None,
        allow_env_fallback: bool | None = None,
        password: str | None = None,
    ) -> dict[str, Any]:
        with self.lock, self.connection:
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")
            new_role = role if role is not None else row["role"]
            if new_role not in VALID_ROLES:
                raise VaultError("Ungültige Rolle", 400)
            new_active = (1 if active else 0) if active is not None else int(row["active"])
            new_fallback = (
                (1 if allow_env_fallback else 0)
                if allow_env_fallback is not None
                else int(row["allow_env_fallback"])
            )
            # Prevent locking out the last active admin
            if row["role"] == "admin" and row["active"] and (new_role != "admin" or not new_active):
                other_admins = self.connection.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1 AND id != ?",
                    (user_id,),
                ).fetchone()[0]
                if other_admins == 0:
                    raise VaultError(
                        "Der letzte aktive Admin kann nicht deaktiviert oder herabgestuft werden",
                        400,
                        "last_admin",
                    )
            new_hash = row["password_hash"]
            if password is not None:
                if len(password) < 8:
                    raise VaultError("Passwort muss mindestens 8 Zeichen lang sein", 400)
                new_hash = hash_password(password)
            now = int(time.time())
            self.connection.execute(
                """
                UPDATE users
                SET role = ?, active = ?, allow_env_fallback = ?, password_hash = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_role, new_active, new_fallback, new_hash, now, user_id),
            )
            updated = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            assert updated is not None
            return self._serialize_user(updated)

    def change_own_password(self, user_id: str, current_password: str, new_password: str) -> None:
        if len(new_password) < 8:
            raise VaultError("Neues Passwort muss mindestens 8 Zeichen lang sein", 400)
        with self.lock, self.connection:
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")
            if not verify_password(current_password, row["password_hash"]):
                raise VaultError("Aktuelles Passwort ist falsch", 403, "invalid_password")
            self.connection.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (hash_password(new_password), int(time.time()), user_id),
            )

    def delete_user(self, user_id: str) -> None:
        with self.lock, self.connection:
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")
            if row["role"] == "admin":
                other_admins = self.connection.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1 AND id != ?",
                    (user_id,),
                ).fetchone()[0]
                if other_admins == 0:
                    raise VaultError(
                        "Der letzte aktive Admin kann nicht gelöscht werden",
                        400,
                        "last_admin",
                    )
            self.connection.execute("DELETE FROM users WHERE id = ?", (user_id,))

    # --- Provider Credentials -----------------------------------------------

    def _get_raw_provider_data(self, user_id: str, provider: str) -> dict[str, str]:
        with self.lock:
            row = self.connection.execute(
                "SELECT ciphertext, nonce FROM provider_credentials WHERE user_id = ? AND provider = ?",
                (user_id, provider),
            ).fetchone()
        if row is None:
            return {}
        return self._decrypt(user_id, provider, bytes(row["ciphertext"]), bytes(row["nonce"]))

    def _get_all_raw_provider_data(self, user_id: str) -> dict[str, dict[str, str]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT provider, ciphertext, nonce FROM provider_credentials WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        result: dict[str, dict[str, str]] = {}
        for row in rows:
            provider = str(row["provider"])
            result[provider] = self._decrypt(
                user_id, provider, bytes(row["ciphertext"]), bytes(row["nonce"])
            )
        return result

    def set_provider_credentials(
        self, user_id: str, provider: str, fields: dict[str, Any]
    ) -> dict[str, Any]:
        spec = PROVIDER_SPECS.get(provider)
        if spec is None:
            raise VaultError(f"Unbekannter Provider '{provider}'", 404, "unknown_provider")
        if self.get_user(user_id) is None:
            raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")

        existing = self._get_raw_provider_data(user_id, provider)
        merged: dict[str, str] = {}
        for field_spec in spec.fields:
            raw_val = fields.get(field_spec.name)
            text = str(raw_val).strip() if raw_val is not None else ""
            if text:
                if field_spec.name == "google_service_account_json":
                    try:
                        parsed = json.loads(text)
                        if not isinstance(parsed, dict) or not parsed.get("private_key"):
                            raise VaultError(
                                "Vertex Service-Account JSON muss ein gültiges Google-JSON-Objekt sein",
                                400,
                            )
                    except json.JSONDecodeError as exc:
                        raise VaultError(
                            "Vertex Service-Account JSON ist kein gültiges JSON", 400
                        ) from exc
                merged[field_spec.name] = text
            elif field_spec.secret and existing.get(field_spec.name):
                # Keep previously stored secret when left blank on partial edit.
                merged[field_spec.name] = existing[field_spec.name]
            elif not field_spec.secret and field_spec.default:
                merged[field_spec.name] = field_spec.default

        # Validate minimum required credentials per provider
        if provider == "google":
            if not merged.get("gemini_api_key") and not merged.get("vertex_project"):
                raise VaultError(
                    "Für Google muss mindestens ein Gemini API Key oder ein Vertex Project angegeben werden",
                    400,
                )
        else:
            for field_spec in spec.fields:
                if field_spec.required and not merged.get(field_spec.name):
                    raise VaultError(
                        f"Pflichtfeld fehlt: {field_spec.label}", 400, "missing_field"
                    )

        hints: list[str] = []
        for field_spec in spec.fields:
            val = merged.get(field_spec.name, "")
            if not val:
                continue
            if field_spec.secret:
                hints.append(mask_secret(val))
            elif field_spec.name in {"alibaba_workspace_id", "vertex_project"}:
                hints.append(val)
        hint_str = " · ".join(hints[:2])

        ciphertext, nonce = self._encrypt(user_id, provider, merged)
        now = int(time.time())
        with self.lock, self.connection:
            self.connection.execute(
                """
                INSERT INTO provider_credentials (user_id, provider, ciphertext, nonce, key_version, hint, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(user_id, provider) DO UPDATE SET
                    ciphertext = excluded.ciphertext,
                    nonce = excluded.nonce,
                    hint = excluded.hint,
                    updated_at = excluded.updated_at
                """,
                (user_id, provider, ciphertext, nonce, hint_str, now),
            )
        return self.list_user_providers(user_id, single_provider=provider)[0]

    def delete_provider_credentials(self, user_id: str, provider: str) -> None:
        if provider not in PROVIDER_SPECS:
            raise VaultError(f"Unbekannter Provider '{provider}'", 404, "unknown_provider")
        with self.lock, self.connection:
            self.connection.execute(
                "DELETE FROM provider_credentials WHERE user_id = ? AND provider = ?",
                (user_id, provider),
            )

    def _env_has_provider(self, provider: str) -> bool:
        s = self.base_settings
        return {
            "modelark": s.modelark_configured,
            "google": s.google_configured,
            "kling": s.kling_configured,
            "alibaba": s.alibaba_configured,
            "meta": s.meta_configured,
            "openai": s.openai_configured,
            "fal": s.fal_configured,
        }.get(provider, False)

    def list_user_providers(
        self, user_id: str, *, single_provider: str | None = None
    ) -> list[dict[str, Any]]:
        user = self.get_user(user_id)
        if user is None:
            raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")
        with self.lock:
            rows = {
                str(r["provider"]): r
                for r in self.connection.execute(
                    "SELECT * FROM provider_credentials WHERE user_id = ?", (user_id,)
                ).fetchall()
            }
        allow_env = bool(user["allow_env_fallback"])
        names = (single_provider,) if single_provider else PROVIDER_ORDER
        items: list[dict[str, Any]] = []
        for pname in names:
            spec = PROVIDER_SPECS[pname]
            row = rows.get(pname)
            raw = (
                self._decrypt(user_id, pname, bytes(row["ciphertext"]), bytes(row["nonce"]))
                if row is not None
                else {}
            )
            env_active = allow_env and self._env_has_provider(pname)
            source = "user" if row is not None else ("env" if env_active else "none")
            field_entries = []
            for f in spec.fields:
                stored_val = raw.get(f.name, "")
                field_entries.append(
                    {
                        "name": f.name,
                        "label": f.label,
                        "secret": f.secret,
                        "required": f.required,
                        "multiline": f.multiline,
                        "placeholder": f.placeholder,
                        "default": f.default,
                        "options": list(f.options),
                        "configured": bool(stored_val),
                        "value": mask_secret(stored_val) if f.secret else stored_val,
                    }
                )
            items.append(
                {
                    "id": spec.id,
                    "label": spec.label,
                    "description": spec.description,
                    "kind": spec.kind,
                    "modalities": list(spec.modalities),
                    "signup_url": spec.signup_url,
                    "source": source,
                    "configured": source != "none",
                    "user_configured": row is not None,
                    "env_fallback_available": env_active,
                    "hint": str(row["hint"]) if row is not None else ("Server-ENV" if env_active else ""),
                    "updated_at": int(row["updated_at"]) if row is not None else None,
                    "fields": field_entries,
                }
            )
        return items

    # --- Effective Settings Resolution --------------------------------------

    def build_effective_settings(self, user_id: str) -> Settings:
        """Return a Settings copy scoped strictly to `user_id`'s credentials."""
        user = self.get_user(user_id)
        if user is None or not user["active"]:
            raise VaultError("Benutzer nicht gefunden oder deaktiviert", 401, "invalid_user")

        effective = self.base_settings.model_copy(deep=True)
        effective.auto_gateway_fallback = bool(user.get("auto_gateway_fallback", True))
        if not user["allow_env_fallback"]:
            effective.ark_api_key = ""
            effective.byteplus_access_key_id = ""
            effective.byteplus_secret_access_key = ""
            effective.byteplus_asset_group_id = ""
            effective.gemini_api_key = ""
            effective.vertex_project = ""
            effective.google_application_credentials = ""
            effective.google_service_account_json = ""
            effective.kling_api_key = ""
            effective.alibaba_api_key = ""
            effective.alibaba_workspace_id = ""
            effective.alibaba_base_url = ""
            effective.meta_api_key = ""
            effective.openai_api_key = ""
            effective.fal_api_key = ""

        stored = self._get_all_raw_provider_data(user_id)

        if "modelark" in stored:
            d = stored["modelark"]
            effective.ark_api_key = d.get("ark_api_key", "")
            effective.byteplus_access_key_id = d.get("byteplus_access_key_id", "")
            effective.byteplus_secret_access_key = d.get("byteplus_secret_access_key", "")
            effective.byteplus_asset_group_id = d.get("byteplus_asset_group_id", "")

        if "google" in stored:
            d = stored["google"]
            effective.gemini_api_key = d.get("gemini_api_key", "")
            effective.vertex_project = d.get("vertex_project", "")
            effective.google_application_credentials = ""
            effective.google_service_account_json = d.get("google_service_account_json", "")
            veo_be = d.get("google_veo_backend", "auto")
            omni_be = d.get("google_omni_backend", "auto")
            if veo_be == "auto":
                effective.google_veo_backend = (
                    "vertex" if effective.vertex_project else "gemini"
                )
            else:
                effective.google_veo_backend = veo_be
            if omni_be == "auto":
                if effective.gemini_api_key and effective.vertex_project:
                    effective.google_omni_backend = "both"
                elif effective.vertex_project:
                    effective.google_omni_backend = "vertex"
                else:
                    effective.google_omni_backend = "gemini"
            else:
                effective.google_omni_backend = omni_be
            if d.get("google_veo_location"):
                effective.google_veo_location = d["google_veo_location"]
            if d.get("google_omni_location"):
                effective.google_omni_location = d["google_omni_location"]

        if "kling" in stored:
            d = stored["kling"]
            effective.kling_api_key = d.get("kling_api_key", "")
            if d.get("kling_base_url"):
                effective.kling_base_url = d["kling_base_url"]

        if "alibaba" in stored:
            d = stored["alibaba"]
            effective.alibaba_api_key = d.get("alibaba_api_key", "")
            effective.alibaba_workspace_id = d.get("alibaba_workspace_id", "")
            effective.alibaba_base_url = ""
            if d.get("alibaba_region"):
                effective.alibaba_region = d["alibaba_region"]

        if "meta" in stored:
            d = stored["meta"]
            effective.meta_api_key = d.get("meta_api_key", "")
            if d.get("meta_base_url"):
                effective.meta_base_url = d["meta_base_url"]

        if "openai" in stored:
            d = stored["openai"]
            effective.openai_api_key = d.get("openai_api_key", "")
            if d.get("openai_base_url"):
                effective.openai_base_url = d["openai_base_url"]

        if "fal" in stored:
            d = stored["fal"]
            effective.fal_api_key = d.get("fal_api_key", "")

        return effective

    # --- Personal API / REST / MCP Tokens -----------------------------------

    @staticmethod
    def _serialize_token(row: sqlite3.Row) -> dict[str, Any]:
        now = int(time.time())
        expires_at = row["expires_at"]
        revoked_at = row["revoked_at"]
        return {
            "id": row["id"],
            "name": row["name"],
            "token_prefix": row["token_prefix"],
            "scopes": json.loads(row["scopes_json"]),
            "created_at": row["created_at"],
            "last_used_at": row["last_used_at"],
            "expires_at": expires_at,
            "revoked_at": revoked_at,
            "active": revoked_at is None and (expires_at is None or expires_at > now),
        }

    def create_token(
        self,
        user_id: str,
        name: str,
        *,
        scopes: list[str] | None = None,
        expires_in_days: int | None = None,
    ) -> dict[str, Any]:
        if self.get_user(user_id) is None:
            raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")
        label = name.strip()
        if not label or len(label) > 80:
            raise VaultError("Token-Name muss zwischen 1 und 80 Zeichen lang sein", 400)
        chosen_scopes = [s for s in (scopes or list(VALID_SCOPES)) if s in VALID_SCOPES]
        if not chosen_scopes:
            raise VaultError("Mindestens ein Scope (rest oder mcp) erforderlich", 400)
        now = int(time.time())
        expires_at = (
            now + int(expires_in_days) * 86_400
            if expires_in_days is not None and int(expires_in_days) > 0
            else None
        )
        raw_token = f"{TOKEN_PREFIX}{secrets.token_urlsafe(27)}"
        token_prefix = raw_token[:12]
        token_hash = _hash_token(raw_token)
        token_id = f"tok_{uuid.uuid4().hex[:12]}"
        with self.lock, self.connection:
            self.connection.execute(
                """
                INSERT INTO api_tokens (id, user_id, name, token_prefix, token_hash, scopes_json, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    token_id,
                    user_id,
                    label,
                    token_prefix,
                    token_hash,
                    json.dumps(sorted(set(chosen_scopes))),
                    expires_at,
                    now,
                ),
            )
            row = self.connection.execute(
                "SELECT * FROM api_tokens WHERE id = ?", (token_id,)
            ).fetchone()
            assert row is not None
            payload = self._serialize_token(row)
        payload["token"] = raw_token
        return payload

    def list_tokens(self, user_id: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM api_tokens WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
        return [self._serialize_token(row) for row in rows]

    def revoke_token(self, user_id: str, token_id: str) -> None:
        now = int(time.time())
        with self.lock, self.connection:
            cur = self.connection.execute(
                "UPDATE api_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE id = ? AND user_id = ?",
                (now, token_id, user_id),
            )
            if cur.rowcount == 0:
                raise VaultError("Token nicht gefunden", 404, "token_not_found")

    def verify_token(
        self, raw_token: str, *, required_scope: str | None = None
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        if not raw_token.startswith(TOKEN_PREFIX):
            return None
        digest = _hash_token(raw_token)
        now = int(time.time())
        with self.lock:
            row = self.connection.execute(
                """
                SELECT t.*, u.username, u.role, u.active AS user_active,
                       u.allow_env_fallback, u.auto_gateway_fallback,
                       u.created_at AS user_created_at,
                       u.updated_at AS user_updated_at
                FROM api_tokens t
                JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = ?
                """,
                (digest,),
            ).fetchone()
        if row is None or not row["user_active"] or row["revoked_at"] is not None:
            return None
        if row["expires_at"] is not None and int(row["expires_at"]) <= now:
            return None
        scopes = json.loads(row["scopes_json"])
        if required_scope and required_scope not in scopes:
            return None
        if row["last_used_at"] is None or now - int(row["last_used_at"]) >= 60:
            with self.lock, self.connection:
                self.connection.execute(
                    "UPDATE api_tokens SET last_used_at = ? WHERE id = ?",
                    (now, row["id"]),
                )
        user = {
            "id": row["user_id"],
            "username": row["username"],
            "role": row["role"],
            "active": bool(row["user_active"]),
            "allow_env_fallback": bool(row["allow_env_fallback"]),
            "auto_gateway_fallback": bool(row["auto_gateway_fallback"]),
            "created_at": row["user_created_at"],
            "updated_at": row["user_updated_at"],
        }
        return user, self._serialize_token(row)

    # --- System settings (admin-managed, ENV fallback when unset) -----------

    def get_setting(self, key: str) -> str | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT value FROM system_settings WHERE key = ?", (key,)
            ).fetchone()
        return str(row["value"]) if row is not None else None

    def set_setting(self, key: str, value: str | None) -> None:
        now = int(time.time())
        with self.lock, self.connection:
            if value is None:
                self.connection.execute(
                    "DELETE FROM system_settings WHERE key = ?", (key,)
                )
            else:
                self.connection.execute(
                    """
                    INSERT INTO system_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        updated_at = excluded.updated_at
                    """,
                    (key, value, now),
                )

    @staticmethod
    def _parse_optional_hours(raw: Any, label: str) -> int | None:
        if raw is None or raw == "":
            return None
        if isinstance(raw, bool):
            raise VaultError(f"{label} muss eine ganze Zahl in Stunden sein", 400)
        try:
            hours = int(raw)
        except (TypeError, ValueError) as exc:
            raise VaultError(f"{label} muss eine ganze Zahl in Stunden sein", 400) from exc
        if hours < RETENTION_MIN_HOURS or hours > RETENTION_MAX_HOURS:
            raise VaultError(
                f"{label} muss zwischen {RETENTION_MIN_HOURS} und {RETENTION_MAX_HOURS} Stunden liegen",
                400,
            )
        return hours

    def set_auto_gateway_fallback(self, user_id: str, enabled: bool) -> dict[str, Any]:
        with self.lock, self.connection:
            cur = self.connection.execute(
                "UPDATE users SET auto_gateway_fallback = ?, updated_at = ? WHERE id = ?",
                (1 if enabled else 0, int(time.time()), user_id),
            )
            if cur.rowcount == 0:
                raise VaultError("Benutzer nicht gefunden", 404, "user_not_found")
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            assert row is not None
            return self._serialize_user(row)

    def get_system_auto_gateway_fallback(self) -> bool:
        raw = self.get_setting(_SETTING_AUTO_GATEWAY_FALLBACK)
        if raw is None:
            return bool(self.base_settings.auto_gateway_fallback)
        return raw.lower() in {"1", "true", "yes", "on"}

    def set_system_auto_gateway_fallback(self, enabled: bool) -> bool:
        self.set_setting(_SETTING_AUTO_GATEWAY_FALLBACK, "true" if enabled else "false")
        return enabled

    def get_retention_overrides(self) -> dict[str, int | None]:
        def _load(key: str) -> int | None:
            raw = self.get_setting(key)
            if raw is None:
                return None
            try:
                val = int(raw)
                return val if RETENTION_MIN_HOURS <= val <= RETENTION_MAX_HOURS else None
            except ValueError:
                return None

        return {
            "media_retention_hours": _load(_SETTING_MEDIA_RETENTION_HOURS),
            "reference_retention_hours": _load(_SETTING_REFERENCE_RETENTION_HOURS),
        }

    def set_retention_overrides(
        self,
        *,
        media_retention_hours: Any = None,
        reference_retention_hours: Any = None,
        update_media: bool = False,
        update_reference: bool = False,
    ) -> dict[str, int | None]:
        if update_media:
            parsed_media = self._parse_optional_hours(
                media_retention_hours, "Aufbewahrung generierter Medien"
            )
            self.set_setting(
                _SETTING_MEDIA_RETENTION_HOURS,
                None if parsed_media is None else str(parsed_media),
            )
        if update_reference:
            parsed_ref = self._parse_optional_hours(
                reference_retention_hours, "Aufbewahrung von Referenz-Uploads"
            )
            self.set_setting(
                _SETTING_REFERENCE_RETENTION_HOURS,
                None if parsed_ref is None else str(parsed_ref),
            )
        return self.get_retention_overrides()
