"""LiveKit through its official server SDK (`livekit-api`): rooms, agent dispatch, egress,
access tokens and webhook verification."""

import asyncio
import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import aiohttp
import jwt
import structlog
from google.protobuf.json_format import Parse, ParseError
from livekit import api as lk

from resana_core.realtime.config import RealtimeSettings
from resana_core.realtime.rules import Grant

log = structlog.get_logger(__name__)

# participant attributes the agents read; values are strings
ATTR_ROLE = "resana.role"
ATTR_AI = "resana.consent.ai_processing"
ATTR_RECORDING = "resana.consent.recording"
ATTR_PARTICIPANT = "resana.participant_id"


class RealtimeUnavailableError(Exception):
    """LiveKit could not be reached or refused the request."""


class WebhookRejectedError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class S3Target:
    bucket: str
    region: str
    endpoint: str | None
    access_key: str
    secret_key: str


def participant_token(
    cfg: RealtimeSettings,
    *,
    room: str,
    identity: str,
    name: str,
    grant: Grant,
    attributes: dict[str, str],
    ttl_seconds: int | None = None,
) -> str:
    """A token for exactly one room with the grants of the participant's role and nothing else:
    no room creation, listing, admin, recording or metadata updates."""
    if not cfg.livekit_api_key or not cfg.livekit_api_secret:
        raise RealtimeUnavailableError("LiveKit credentials are not configured")
    video = lk.VideoGrants(
        room_join=True,
        room=room,
        can_publish=grant.can_publish,
        can_publish_sources=list(grant.sources) if grant.can_publish else [],
        can_subscribe=grant.can_subscribe,
        can_publish_data=grant.can_publish_data,
        can_update_own_metadata=False,
        hidden=grant.hidden or None,
    )
    return (
        lk.AccessToken(cfg.livekit_api_key, cfg.livekit_api_secret.get_secret_value())
        .with_identity(identity)
        .with_name(name)
        .with_kind("standard")
        .with_grants(video)
        .with_attributes(attributes)
        .with_ttl(timedelta(seconds=ttl_seconds or cfg.livekit_token_ttl_seconds))
        .to_jwt()
    )


def verify_webhook(cfg: RealtimeSettings, body: bytes, authorization: str) -> lk.WebhookEvent:
    """Check the JWT LiveKit signs every webhook with (HS256, issuer = API key) and the body's
    SHA-256 it carries, then parse the event."""
    key = cfg.webhook_api_key or cfg.livekit_api_key
    if not key or not cfg.livekit_api_secret:
        raise WebhookRejectedError("webhooks are not configured")
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise WebhookRejectedError("missing authorization")
    try:
        claims = jwt.decode(
            token,
            cfg.livekit_api_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=key,
            leeway=60,
            options={"require": ["exp", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise WebhookRejectedError(f"invalid signature: {exc}") from exc
    claimed = str(claims.get("sha256") or "")
    try:
        expected = base64.b64decode(claimed, validate=True)
    except ValueError as exc:
        raise WebhookRejectedError("malformed body hash") from exc
    if not claimed or not hmac.compare_digest(hashlib.sha256(body).digest(), expected):
        raise WebhookRejectedError("body hash mismatch")
    try:
        return Parse(body.decode(), lk.WebhookEvent(), ignore_unknown_fields=True)
    except (ParseError, UnicodeDecodeError) as exc:
        raise WebhookRejectedError("malformed event") from exc


def _unavailable(exc: BaseException) -> RealtimeUnavailableError:
    return RealtimeUnavailableError(str(exc) or exc.__class__.__name__)


class LiveKitGateway:
    """Room lifecycle, explicit agent dispatch and egress against one LiveKit deployment."""

    def __init__(self, cfg: RealtimeSettings) -> None:
        self.cfg = cfg
        self._api: lk.LiveKitAPI | None = None
        self._lock = asyncio.Lock()

    async def _client(self) -> lk.LiveKitAPI:
        if not self.cfg.enabled:
            raise RealtimeUnavailableError("realtime is not configured")
        async with self._lock:
            if self._api is None:
                secret = self.cfg.livekit_api_secret
                self._api = lk.LiveKitAPI(
                    self.cfg.livekit_url,
                    self.cfg.livekit_api_key,
                    secret.get_secret_value() if secret else "",
                    timeout=aiohttp.ClientTimeout(total=self.cfg.api_timeout_seconds),
                    failover=False,
                )
            return self._api

    async def aclose(self) -> None:
        if self._api is not None:
            await self._api.aclose()
            self._api = None

    async def ensure_room(
        self,
        name: str,
        *,
        max_participants: int,
        metadata: dict[str, Any],
    ) -> str:
        """Create the room (idempotent in LiveKit: an existing room is returned)."""
        client = await self._client()
        try:
            room = await client.room.create_room(
                lk.CreateRoomRequest(
                    name=name,
                    empty_timeout=self.cfg.empty_timeout_seconds,
                    departure_timeout=self.cfg.departure_timeout_seconds,
                    max_participants=max_participants,
                    metadata=json.dumps(metadata, separators=(",", ":")),
                )
            )
        except (lk.ServerError, aiohttp.ClientError, TimeoutError) as exc:
            raise _unavailable(exc) from exc
        return str(room.sid)

    async def delete_room(self, name: str) -> None:
        client = await self._client()
        try:
            await client.room.delete_room(lk.DeleteRoomRequest(room=name))
        except lk.ServerError as exc:
            if exc.code == lk.ServerErrorCode.NOT_FOUND:
                return
            raise _unavailable(exc) from exc
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise _unavailable(exc) from exc

    async def live_rooms(self, names: list[str]) -> set[str]:
        if not names:
            return set()
        client = await self._client()
        try:
            listed = await client.room.list_rooms(lk.ListRoomsRequest(names=names))
        except (lk.ServerError, aiohttp.ClientError, TimeoutError) as exc:
            raise _unavailable(exc) from exc
        return {r.name for r in listed.rooms}

    async def dispatch_agent(self, room: str, metadata: dict[str, Any]) -> str:
        """Explicitly dispatch the voice agent once per room."""
        client = await self._client()
        try:
            existing = await client.agent_dispatch.list_dispatch(room)
            for dispatch in existing:
                if dispatch.agent_name == self.cfg.agent_name:
                    return str(dispatch.id)
            created = await client.agent_dispatch.create_dispatch(
                lk.CreateAgentDispatchRequest(
                    agent_name=self.cfg.agent_name,
                    room=room,
                    metadata=json.dumps(metadata, ensure_ascii=False, separators=(",", ":")),
                )
            )
        except (lk.ServerError, aiohttp.ClientError, TimeoutError) as exc:
            raise _unavailable(exc) from exc
        return str(created.id)

    async def start_recording(
        self, room: str, *, audio_only: bool, filepath: str, s3: S3Target
    ) -> str:
        client = await self._client()
        output = lk.EncodedFileOutput(
            file_type=lk.EncodedFileType.OGG if audio_only else lk.EncodedFileType.MP4,
            filepath=filepath,
            disable_manifest=True,
            s3=lk.S3Upload(
                access_key=s3.access_key,
                secret=s3.secret_key,
                region=s3.region,
                endpoint=s3.endpoint or "",
                bucket=s3.bucket,
                force_path_style=bool(s3.endpoint),
            ),
        )
        try:
            info = await client.egress.start_room_composite_egress(
                lk.RoomCompositeEgressRequest(
                    room_name=room, audio_only=audio_only, file_outputs=[output]
                )
            )
        except (lk.ServerError, aiohttp.ClientError, TimeoutError) as exc:
            raise _unavailable(exc) from exc
        return str(info.egress_id)

    async def stop_recording(self, egress_id: str) -> None:
        client = await self._client()
        try:
            await client.egress.stop_egress(lk.StopEgressRequest(egress_id=egress_id))
        except lk.ServerError as exc:
            if exc.code in (lk.ServerErrorCode.NOT_FOUND, lk.ServerErrorCode.FAILED_PRECONDITION):
                return
            raise _unavailable(exc) from exc
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise _unavailable(exc) from exc


__all__ = [
    "ATTR_AI",
    "ATTR_PARTICIPANT",
    "ATTR_RECORDING",
    "ATTR_ROLE",
    "LiveKitGateway",
    "RealtimeUnavailableError",
    "S3Target",
    "WebhookRejectedError",
    "participant_token",
    "verify_webhook",
]
