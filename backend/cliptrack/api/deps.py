"""Application runtime state and per-launch token authentication dependency."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any

from fastapi import Header, HTTPException, Request, status

from cliptrack.config import AppConfig
from cliptrack.db import Database
from cliptrack.providers.manager import ProviderManager
from cliptrack.scheduler import TrackingScheduler
from cliptrack.secrets_store import SecretsStore
from cliptrack.updater.engine import UpdateEngine


@dataclass
class AppRuntime:
    """Shared in-process services attached to FastAPI app.state."""

    config: AppConfig
    db: Database
    secrets: SecretsStore
    providers: ProviderManager
    scheduler: TrackingScheduler
    updater: UpdateEngine | None = None
    base_url: str = ""
    cache_version: int = 0
    response_cache: dict[tuple[Any, ...], Any] = field(default_factory=dict)
    safe_mode_reason: str | None = None


def get_runtime(request: Request) -> AppRuntime:
    runtime: AppRuntime = request.app.state.runtime
    return runtime


def require_launch_token(
    request: Request,
    x_cliptrack_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """Reject every /api/* request unless it presents the per-launch secret token."""
    runtime = get_runtime(request)
    expected = runtime.config.launch_token
    presented = x_cliptrack_token
    if not presented and authorization and authorization.lower().startswith("bearer "):
        presented = authorization[7:].strip()
    if not presented or not secrets.compare_digest(presented, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid ClipTrack launch token.",
        )
