"""Shared provider interface, typed errors, and normalized result schema."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field


class ProviderErrorCode(StrEnum):
    NOT_FOUND = "NOT_FOUND"
    PRIVATE_ACCOUNT = "PRIVATE_ACCOUNT"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_FAILED = "AUTH_FAILED"
    PROVIDER_DOWN = "PROVIDER_DOWN"
    CHECKPOINT_REQUIRED = "CHECKPOINT_REQUIRED"


class ProviderError(Exception):
    """Typed error raised by every data provider."""

    def __init__(
        self,
        code: ProviderErrorCode,
        message: str,
        *,
        provider: str = "",
        retryable: bool = True,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.provider = provider
        self.retryable = retryable


class ReelFetchResult(BaseModel):
    """Normalized Reel snapshot returned by any provider."""

    shortcode: str
    owner_id: str | None = None
    owner_username: str | None = None
    views: int
    likes: int | None = None
    comments: int | None = None
    caption: str | None = None
    thumbnail_url: str | None = None
    duration_sec: float | None = None
    posted_at: datetime | None = None
    is_available: bool = True
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source_provider: str = ""
    confidence: str = "scraped"
    extra_metrics: dict[str, float] = Field(default_factory=dict)


class ProfileFetchResult(BaseModel):
    """Normalized Instagram profile metadata for a clipper account."""

    username: str
    owner_id: str | None = None
    full_name: str | None = None
    biography: str | None = None
    profile_pic_url: str | None = None
    followers_count: int | None = None
    following_count: int | None = None
    posts_count: int | None = None
    is_verified: bool = False
    is_private: bool = False
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source_provider: str = "session"


class BaseProvider(Protocol):
    """Interface implemented by all Reel data providers."""

    name: str
    confidence: str

    async def fetch_reel(self, shortcode_or_url: str) -> ReelFetchResult:
        """Fetch current metrics and metadata for a reel."""
        ...
