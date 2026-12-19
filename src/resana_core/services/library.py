"""Saved prompts: text a team reuses with the assistant. Every change of the text is a version;
an older one can be put back in use. ``{name}`` in the text is a blank the person fills in."""

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import conflict, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.models import SavedPrompt, SavedPromptVersion
from resana_core.services import orgs

MOST = 200
BLANK = re.compile(r"\{([^{}\n]{1,40})\}")


def blanks(text: str) -> list[str]:
    return list(dict.fromkeys(b.strip() for b in BLANK.findall(text) if b.strip()))[:10]


async def listing(
    session: AsyncSession, org_id: str, user_id: str
) -> list[tuple[SavedPrompt, SavedPromptVersion]]:
    rows = await session.execute(
        select(SavedPrompt, SavedPromptVersion)
        .join(
            SavedPromptVersion,
            (SavedPromptVersion.prompt_id == SavedPrompt.id)
            & (SavedPromptVersion.version == SavedPrompt.version),
        )
        .where(
            SavedPrompt.org_id == org_id,
            or_(SavedPrompt.shared.is_(True), SavedPrompt.owner_id == user_id),
        )
        .order_by(SavedPrompt.updated_at.desc())
    )
    return [(p, v) for p, v in rows]


async def get(
    session: AsyncSession, org_id: str, prompt_id: str, user_id: str, *, write: bool = False
) -> SavedPrompt:
    row = await session.get(SavedPrompt, prompt_id, with_for_update=write)
    if row is None or row.org_id != org_id or not (row.shared or row.owner_id == user_id):
        raise not_found("prompt")
    if write and row.owner_id != user_id:
        await orgs.require_role(session, org_id, user_id, orgs.MANAGERS)
    return row


async def versions(session: AsyncSession, prompt_id: str) -> list[SavedPromptVersion]:
    query = select(SavedPromptVersion).where(SavedPromptVersion.prompt_id == prompt_id)
    rows = await session.scalars(query.order_by(SavedPromptVersion.version.desc()).limit(30))
    return list(rows.all())


async def save(
    session: AsyncSession,
    *,
    org_id: str,
    user_id: str,
    title: str,
    text: str,
    shared: bool,
    note: str = "",
    prompt_id: str | None = None,
    base: int | None = None,
    agent: str = "resana.hire_copilot",
) -> SavedPrompt:
    title, text = " ".join(title.split()), text.strip()
    if not 2 <= len(title) <= 160:
        raise invalid("the title needs 2 to 160 characters", field="title")
    if not 3 <= len(text) <= 6000:
        raise invalid("the text needs 3 to 6000 characters", field="text")
    if prompt_id is None:
        count = await session.scalar(select(func.count()).where(SavedPrompt.org_id == org_id))
        if int(count or 0) >= MOST:
            raise conflict(f"an organization can have {MOST} saved prompts; delete one first")
        row = SavedPrompt(id=new_id("prm"), org_id=org_id, owner_id=user_id, agent=agent, version=0)
        row.title, row.shared = title, shared
        session.add(row)
        await session.flush()
        newest, old = 0, None
    else:
        row = await get(session, org_id, prompt_id, user_id, write=True)
        if base is not None and base != row.version:
            raise conflict("someone changed this prompt since you opened it; reload it")
        newest = int(
            await session.scalar(
                select(func.max(SavedPromptVersion.version)).where(
                    SavedPromptVersion.prompt_id == row.id
                )
            )
            or 0
        )
        old = await session.get(SavedPromptVersion, (row.id, row.version))
        row.title, row.shared = title, shared
    if old is None or old.text != text:
        row.version = newest + 1
        session.add(
            SavedPromptVersion(
                prompt_id=row.id,
                version=row.version,
                text=text,
                note=note.strip()[:200] or None,
                created_by=user_id,
                created_at=datetime.now(UTC),
            )
        )
    await session.flush()
    return row


async def use_version(
    session: AsyncSession, org_id: str, prompt_id: str, user_id: str, version: int
) -> SavedPrompt:
    row = await get(session, org_id, prompt_id, user_id, write=True)
    if await session.get(SavedPromptVersion, (row.id, version)) is None:
        raise not_found("version")
    row.version = version
    return row


async def remove(session: AsyncSession, org_id: str, prompt_id: str, user_id: str) -> None:
    await session.delete(await get(session, org_id, prompt_id, user_id, write=True))


def view(row: SavedPrompt, version: SavedPromptVersion) -> dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "text": version.text,
        "version": row.version,
        "shared": row.shared,
        "owner_id": row.owner_id,
        "blanks": blanks(version.text),
    }
