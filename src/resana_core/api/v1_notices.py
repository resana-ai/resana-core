"""How the signed-in person wants to be told: e-mail, their own chats and quiet hours."""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from resana_core.deps import Db, Rt, UserCaller
from resana_core.models import NotificationPreference
from resana_core.services import notices, person_chats

router = APIRouter(prefix="/platform/v1/me/notice-settings", tags=["notifications"])


class NoticeSettingsIn(BaseModel):
    """Leave a field out to keep it as it is."""

    modes: dict[str, str] | None = Field(None, description="kind: inbox, now or digest (e-mail)")
    chats: dict[str, list[str]] | None = Field(
        None, description="telegram, bale or sms: the kinds sent there; the others stay as they are"
    )
    digest: str | None = Field(None, description="off, daily or weekly")
    digest_at: str | None = Field(None, description="HH:MM in the person's time zone")
    quiet_hours: dict[str, Any] | None = None


async def _view(session: Db, rt: Rt, who: UserCaller) -> dict[str, Any]:
    pref = await session.get(NotificationPreference, who.me.id)
    return {
        **notices.view(pref),
        "kinds": list(notices.KINDS),
        "chat_states": await person_chats.states(session, rt, who.me.id),
    }


@router.get("")
async def read(who: UserCaller, session: Db, rt: Rt) -> dict[str, Any]:
    return await _view(session, rt, who)


@router.put("")
async def change(body: NoticeSettingsIn, who: UserCaller, session: Db, rt: Rt) -> dict[str, Any]:
    """Linking a chat is a step the person takes in the chat itself, on the notifications page."""
    before = notices.view(await session.get(NotificationPreference, who.me.id))
    given = body.model_dump(exclude_none=True)
    if "modes" in given:
        given["modes"] = {**before["modes"], **given["modes"]}
    await notices.save(session, who.me, {**before, **given})
    await session.flush()
    return await _view(session, rt, who)
