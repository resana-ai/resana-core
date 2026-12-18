"""Configuration of the realtime module (`CORE_REALTIME__*`, nested under the Core settings)."""

from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator

SessionKind = Literal["voice_screening", "interview", "call"]


class RealtimeSettings(BaseModel):
    """LiveKit, agent dispatch, join links, recording and retention.

    Realtime is off until `livekit_url`, `livekit_api_key` and `livekit_api_secret` are set; the
    Platform API then answers `503 realtime_unavailable` instead of creating sessions.
    """

    livekit_url: str | None = None
    """Server API URL Core calls (Twirp over HTTP), e.g. `http://livekit:7880`."""
    livekit_public_url: str | None = None
    """WebSocket URL handed to browsers and apps, e.g. `wss://rtc.resana.ai`. Defaults to
    `livekit_url` with a ws scheme."""
    livekit_api_key: str | None = None
    livekit_api_secret: SecretStr | None = None
    webhook_api_key: str | None = None
    """API key LiveKit signs webhooks with; defaults to `livekit_api_key`."""
    api_timeout_seconds: float = 8.0

    agent_name: str = "resana-voice"
    """Name the voice agent worker registers with; sessions dispatch it explicitly."""
    agent_scopes: str = "core.realtime:agent core.ai:chat"
    """Scopes of the session-bound token the agent gets for the AI endpoint and its report."""

    join_link_ttl_minutes: int = Field(default=120, ge=5)
    join_link_max_ttl_minutes: int = Field(default=72 * 60, ge=5)
    join_link_max_uses: int = Field(default=5, ge=1, le=50)
    """A link can be redeemed again to reconnect after a dropped call, up to this many times."""
    join_url_template: str | None = None
    """Default link for people without accounts, `{code}` is replaced, e.g.
    `https://hire.resana.ai/call/{code}`; products may pass their own per request."""
    join_attempts_per_ip: int = Field(default=60, ge=1)
    join_attempts_per_code: int = Field(default=20, ge=1)
    join_attempts_window_seconds: int = Field(default=600, ge=10)
    """Rate limit of the public join endpoints, per client address and per link."""
    livekit_token_ttl_seconds: int = Field(default=600, ge=60, le=6 * 3600)
    """Lifetime of a LiveKit access token. It is only needed to connect; LiveKit refreshes the
    credentials of connected clients itself."""

    max_duration_seconds: dict[str, int] = Field(
        default_factory=lambda: {"voice_screening": 600, "interview": 3600, "call": 1800}
    )
    min_duration_seconds: int = Field(default=60, ge=1)
    max_duration_ceiling_seconds: int = 3 * 3600
    session_window_days: int = Field(default=7, ge=1)
    """How long a session stays joinable when the product sets no `expires_at`."""
    session_window_max_days: int = Field(default=60, ge=1)
    empty_timeout_seconds: int = 300
    departure_timeout_seconds: int = 30
    end_grace_seconds: int = 60
    transcript_wait_minutes: int = 15
    """After a session ends, how long Core waits for the agent's transcript before marking it
    failed."""

    recording_enabled: bool = False
    """Requires LiveKit Egress and S3 storage (`CORE_STORAGE_BACKEND=s3`)."""
    recording_retention_days: int = Field(default=30, ge=1, le=3650)
    transcript_retention_days: int = Field(default=90, ge=1, le=3650)
    egress_s3_endpoint: str | None = None
    """S3 endpoint as the egress service reaches it, when it differs from Core's."""

    reaper_interval_seconds: float = 30.0

    @model_validator(mode="after")
    def _ttl_order(self) -> RealtimeSettings:
        if self.join_link_ttl_minutes > self.join_link_max_ttl_minutes:
            raise ValueError("join_link_ttl_minutes must not exceed join_link_max_ttl_minutes")
        if self.min_duration_seconds > self.max_duration_ceiling_seconds:
            raise ValueError("min_duration_seconds must not exceed max_duration_ceiling_seconds")
        if self.session_window_days > self.session_window_max_days:
            raise ValueError("session_window_days must not exceed session_window_max_days")
        return self

    @property
    def enabled(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)

    @property
    def public_url(self) -> str:
        if self.livekit_public_url:
            return self.livekit_public_url
        url = self.livekit_url or ""
        return url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)

    def default_duration(self, kind: str) -> int:
        return int(self.max_duration_seconds.get(kind, 1800))


__all__ = ["RealtimeSettings", "SessionKind"]
