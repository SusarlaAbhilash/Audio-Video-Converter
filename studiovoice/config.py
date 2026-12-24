"""All runtime configuration, read from the environment and validated once at start-up."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _i(name, default):
    return int(os.environ.get(name, default))


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("STUDIOVOICE_DATA_DIR", ROOT / "var")))
    database: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_DATABASE_BACKEND", "sqlite"))
    storage: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_STORAGE_BACKEND", "gcs" if os.environ.get("STUDIOVOICE_GCS_BUCKET") else "local"))
    bucket: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_GCS_BUCKET", ""))
    gcp_project: str = field(default_factory=lambda: os.environ.get("GOOGLE_CLOUD_PROJECT", ""))
    prefix: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_COLLECTION_PREFIX", "sv2_"))
    owner_email: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_OWNER_EMAIL", "").strip().lower())
    owner_id: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_OWNER_ID", "studiovoice-owner"))
    password_hash: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_ADMIN_PASSWORD_HASH", "").strip())
    session_secret: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_SESSION_SECRET", "").strip())
    session_ttl: int = field(default_factory=lambda: max(3600, min(30 * 86400, _i("STUDIOVOICE_SESSION_TTL_SECONDS", 7 * 86400))))
    cookie_secure: bool = field(default_factory=lambda: os.environ.get("STUDIOVOICE_COOKIE_SECURE", "true").lower() != "false")
    max_shots: int = field(default_factory=lambda: _i("STUDIOVOICE_MAX_SHOTS", 1500))
    max_upload_mb: int = field(default_factory=lambda: _i("STUDIOVOICE_MAX_UPLOAD_MB", 2048))
    max_attempts: int = field(default_factory=lambda: _i("STUDIOVOICE_MAX_ATTEMPTS", 3))
    lease_seconds: int = field(default_factory=lambda: _i("STUDIOVOICE_LEASE_SECONDS", 120))
    shot_timeout: int = field(default_factory=lambda: _i("STUDIOVOICE_SHOT_TIMEOUT", 6 * 3600))
    daily_render_minutes: int = field(default_factory=lambda: _i("STUDIOVOICE_DAILY_RENDER_MINUTES", 240))
    ai_budget_usd: float = field(default_factory=lambda: float(os.environ.get("STUDIOVOICE_AI_MONTHLY_BUDGET_USD", "0")))
    model_dir: Path = field(default_factory=lambda: Path(os.environ.get("STUDIOVOICE_MODEL_DIR", ROOT / "models")))
    blender_python: str = field(default_factory=lambda: os.environ.get("STUDIOVOICE_BLENDER_PYTHON", ""))
    worker_pools: tuple = field(default_factory=lambda: tuple(p for p in os.environ.get("STUDIOVOICE_WORKER_POOLS", "cpu,render,ai").split(",") if p))

    def problems(self) -> list[str]:
        out = []
        if not self.owner_email:
            out.append("STUDIOVOICE_OWNER_EMAIL is not set")
        if not self.password_hash.startswith("scrypt$"):
            out.append("STUDIOVOICE_ADMIN_PASSWORD_HASH is missing (run tools/generate_password_hash.py)")
        if len(self.session_secret) < 32:
            out.append("STUDIOVOICE_SESSION_SECRET must be at least 32 characters")
        if self.database not in ("sqlite", "firestore"):
            out.append("STUDIOVOICE_DATABASE_BACKEND must be sqlite or firestore")
        if self.storage == "gcs" and not self.bucket:
            out.append("STUDIOVOICE_GCS_BUCKET is required for gcs storage")
        return out


_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset(**overrides) -> Settings:
    """Rebuild settings (tests)."""
    global _settings
    _settings = Settings(**overrides)
    from .store import db, blobs
    db.reset(); blobs.reset()
    return _settings
