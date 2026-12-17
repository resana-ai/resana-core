"""Job search over every source, for people, products and agents. See docs/contract.md, "Job
search": what each field means, the states of a source and what its terms ask of a reader."""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from resana_core.deps import Authed, Caller, Db, Rt, UserCaller
from resana_core.errors import ProblemError
from resana_core.providers.job_sources import SOURCES
from resana_core.services import job_alerts, job_channels, job_import, job_search

router = APIRouter(prefix="/platform/v1/job-search", tags=["job search"])


class BoardIn(BaseModel):
    address: str = Field(max_length=600)


class SentenceIn(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    locale: str = "fa"


class SavedIn(BaseModel):
    name: str
    query: dict[str, Any]
    channels: list[str] = ["in_app"]
    schedule: dict[str, Any] | None = Field(
        default=None, description="Days and a time; null tells about new jobs as they are found"
    )
    enabled: bool | None = None


class ChannelIn(BaseModel):
    provider: str = Field(max_length=12, description="telegram or bale")


class OriginIn(BaseModel):
    platform: str = Field(default="other", max_length=20)
    channel: str | None = Field(default=None, max_length=120)
    channel_title: str | None = Field(default=None, max_length=200)
    message_id: str | None = Field(default=None, max_length=60)
    posted_at: str | None = Field(default=None, max_length=40)


class ImportIn(BaseModel):
    input: str = Field(description="A link, or the text of a post", max_length=20_000)
    origin: OriginIn | None = Field(default=None, description="Where a forwarded post came from")


class ImportedIn(BaseModel):
    draft: dict[str, Any] = Field(
        description="title (required), company, place, remote, mode (remote, hybrid, on_site), "
        "type, level (intern, junior, mid, senior, lead), pay {min, max, currency, period} with "
        "IRT for toman, pay_text, tags, contacts [{kind, value}], expires_at and text"
    )
    origin: dict[str, Any] = Field(
        default={}, description="origin from the answer of /job-search/import, unchanged"
    )


async def _limit(rt: Rt, who: Caller, name: str, most: int) -> None:
    allowed, retry = await rt.limiter.hit(f"{name}:{who.sub}", limit=most, window_seconds=60)
    if not allowed:
        raise ProblemError(429, "rate_limited", "too many searches", retry_after=retry)


@router.get("")
async def search(
    who: Authed,
    session: Db,
    rt: Rt,
    q: Annotated[str, Query(max_length=100)] = "",
    place: Annotated[str, Query(max_length=60)] = "",
    company: Annotated[str, Query(max_length=80)] = "",
    type: str = "",
    days: int = 0,
    remote: bool = False,
    pay: bool = False,
    order: str = "match",
    sources: Annotated[str, Query(max_length=300, description="Comma separated ids")] = "",
    live: Annotated[bool, Query(description="Ask the sources that search per request")] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Jobs from every source with the state of each. Without ``live`` the words stay in Core."""
    await _limit(rt, who, "job-search-live" if live else "job-search", 20 if live else 120)
    query = job_search.clean(
        {"q": q, "place": place, "company": company, "type": type, "days": days, "remote": remote,
         "pay": pay, "order": order, "sources": sources}
    )  # fmt: skip
    return await job_search.search(
        session, rt, query, user_id=who.user.id if who.user else None, live=live,
        onward=await job_search.leaves(session, who.client_id), limit=limit,
    )  # fmt: skip


@router.get("/sources")
async def sources(who: Authed, rt: Rt) -> dict[str, Any]:
    """Every source, how it is read, its terms and when they were read."""
    return {
        "items": [
            {
                "id": s.id,
                "name": {"en": s.en, "fa": s.fa},
                "how": s.how,
                "every_minutes": int(s.every.total_seconds() // 60),
                "terms_url": s.terms,
                "terms_read_on": s.read_on,
                "rule": s.rule,
                "home": s.home,
                "may_leave_resana": s.onward,
                "off": job_search.off(rt, s.id),
            }
            for s in SOURCES.values()
        ],
        "connectors": [
            {"id": c, "name": job_search.label(c), "connected": job_search.connected(rt, c)}
            for c in job_search.CONNECTORS
        ],
    }


@router.post("/filters")
async def filters(body: SentenceIn, who: UserCaller, rt: Rt) -> dict[str, Any]:
    """Filters proposed from a sentence; nothing is searched or saved."""
    await _limit(rt, who, "job-search-ai", 10)
    return await job_search.from_sentence(rt, text=body.text, locale=body.locale)


@router.get("/boards")
async def boards(who: UserCaller, session: Db) -> dict[str, Any]:
    rows = await job_search.boards(session, who.me.id)
    return {"items": [job_search.board_view(b) for b in rows]}


@router.post("/boards", status_code=201)
async def add_board(body: BoardIn, who: UserCaller, session: Db, rt: Rt) -> dict[str, Any]:
    """Add an employer's board by address. It is read once; one without jobs is refused."""
    await _limit(rt, who, "job-board", 6)
    row = await job_search.add_board(session, rt, user_id=who.me.id, address=body.address)
    return job_search.board_view(row)


@router.delete("/boards/{board_id}", status_code=204)
async def remove_board(board_id: str, who: UserCaller, session: Db) -> None:
    await job_search.remove_board(session, user_id=who.me.id, board_id=board_id)


@router.get("/saved")
async def saved(who: UserCaller, session: Db) -> dict[str, Any]:
    return {"items": [job_alerts.view(r) for r in await job_alerts.saved(session, who.me.id)]}


@router.post("/saved", status_code=201)
async def save(body: SavedIn, who: UserCaller, session: Db, rt: Rt) -> dict[str, Any]:
    row = await job_alerts.save(session, rt, user=who.me, raw=body.model_dump())
    return job_alerts.view(row)


@router.put("/saved/{search_id}")
async def change(
    search_id: str, body: SavedIn, who: UserCaller, session: Db, rt: Rt
) -> dict[str, Any]:
    row = await job_alerts.save(session, rt, user=who.me, raw=body.model_dump(), row_id=search_id)
    return job_alerts.view(row)


@router.delete("/saved/{search_id}", status_code=204)
async def forget(search_id: str, who: UserCaller, session: Db) -> None:
    await session.delete(await job_alerts.mine(session, who.me.id, search_id))


@router.get("/channels")
async def channels(who: UserCaller, session: Db) -> dict[str, Any]:
    return {"items": await job_channels.views(session, who.me.id)}


@router.post("/channels", status_code=201)
async def connect_channel(body: ChannelIn, who: UserCaller, session: Db, rt: Rt) -> dict[str, Any]:
    """A one-time code. The owner makes the bot an administrator of the channel and posts the code
    there; from then on its new job posts are shown in the job search, with a link to the post."""
    await _limit(rt, who, "job-channel", 6)
    return await job_channels.start(session, rt, user_id=who.me.id, provider=body.provider)


@router.delete("/channels/{channel_id}", status_code=204)
async def stop_channel(channel_id: str, who: UserCaller, session: Db) -> None:
    await job_channels.stop(session, user_id=who.me.id, channel_id=channel_id)


@router.delete("/channels/{channel_id}/jobs/{message_id}", status_code=204)
async def end_channel_job(channel_id: str, message_id: str, who: UserCaller, session: Db) -> None:
    """Take one post out of the search; a later edit of it does not bring it back."""
    await job_channels.end_job(
        session, user_id=who.me.id, channel_id=channel_id, message_id=message_id
    )


@router.post("/import")
async def import_job(body: ImportIn, who: UserCaller, session: Db, rt: Rt) -> dict[str, Any]:
    """A draft from one link or text. Nothing is saved, and a text goes to no model."""
    await _limit(rt, who, "job-import", 20)
    return await job_import.read(
        session, user_id=who.me.id, raw=body.input,
        origin=body.origin.model_dump() if body.origin else None,
    )  # fmt: skip


@router.get("/imported")
async def imported(who: UserCaller, session: Db) -> dict[str, Any]:
    return {"items": [job_import.view(r) for r in await job_import.mine(session, who.me.id)]}


@router.post("/imported", status_code=201)
async def keep(
    body: ImportedIn, who: UserCaller, session: Db, response: Response
) -> dict[str, Any]:
    """Save a draft the person has checked. The same post or text again answers 200 with the job."""
    row, new = await job_import.save(
        session, user_id=who.me.id, draft=body.draft, origin=body.origin
    )
    if not new:
        response.status_code = 200
    return job_import.view(row)


@router.put("/imported/{job_id}")
async def correct(job_id: str, body: ImportedIn, who: UserCaller, session: Db) -> dict[str, Any]:
    """Correct the fields of a saved job; where it came from stays."""
    row = await job_import.change(session, user_id=who.me.id, job_id=job_id, draft=body.draft)
    return job_import.view(row)


@router.delete("/imported/{job_id}", status_code=204)
async def drop(job_id: str, who: UserCaller, session: Db) -> None:
    await session.delete(await job_import.one(session, who.me.id, job_id, writing=True))
