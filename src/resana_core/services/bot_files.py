"""A file a person sent to a bot, fetched for the product that took the message.

Only a file named in an update Core handed to that product, through the bot it came from. The file
is checked like any upload (its type from its bytes, the malware scanner when there is one) and
becomes the product's own Core file; asking again returns the same one. The bot's token is part of
the download address, so neither that address nor an error that holds it leaves this module.
"""

import hashlib
import mimetypes
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, not_found
from resana_core.models import Connection, MessengerUpdate, StoredFile
from resana_core.providers.messengers import BotApi, MessengerError
from resana_core.runtime import Runtime
from resana_core.services import connectors, files

LARGEST = 20 * 1024 * 1024  # what the Bot API lets a bot download
FIELDS = ("message", "edited_message", "channel_post", "edited_channel_post")
TAKEN = ("sending", "delivered")  # an update the product has, or is being handed now
MOST = 40  # files of one update: a photo comes in several sizes


def mark(file_id: str) -> str:
    return hashlib.sha256(file_id.encode()).hexdigest()


def named(update: dict[str, Any]) -> dict[str, Any]:
    """The files an update names, by the hash of their id; the ids themselves are not kept."""
    found: dict[str, Any] = {}
    todo: list[Any] = [update.get(name) for name in FIELDS]
    while todo and len(found) < MOST:
        part = todo.pop(0)
        if isinstance(part, list):
            todo.extend(part)
        elif isinstance(part, dict):
            file_id = part.get("file_id")
            if isinstance(file_id, str) and 0 < len(file_id) <= 300:
                found[mark(file_id)] = None
            todo.extend(v for v in part.values() if isinstance(v, (dict, list)))
    return found


async def fetch(
    session: AsyncSession,
    rt: Runtime,
    connection: Connection,
    *,
    org_id: str,
    product: str,
    update_id: int,
    file_id: str,
    name: str | None,
) -> StoredFile:
    row = await session.scalar(
        select(MessengerUpdate)
        .where(
            MessengerUpdate.connection_id == connection.id,
            MessengerUpdate.update_id == update_id,
            MessengerUpdate.product == product,
            MessengerUpdate.status.in_(TAKEN),
        )
        .with_for_update()
    )
    key = mark(file_id)
    if row is None or key not in row.files:
        raise ProblemError(
            404, "file_not_found", "no update that reached the product names this file"
        )
    if kept := row.files[key]:
        stored = await files.load(session, str(kept))
        if stored.org_id != org_id:  # taken for another organization: it stays there
            raise not_found("file")
        return stored
    api = connectors.bot_api(rt, connection)
    if not isinstance(api, BotApi):
        raise not_found("file")
    try:
        path, data = await api.download(file_id, most=LARGEST)
    except MessengerError as exc:
        if exc.code == "too_large":
            raise ProblemError(
                413, "too_large", "the file is too large", max_bytes=LARGEST
            ) from None
        raise ProblemError(
            502, "provider_failed", "the messenger did not give the file; try again"
        ) from None
    shown = (name or path.rsplit("/", 1)[-1]).strip() or "file"
    # Telegram names voice notes .oga
    guess = "audio/ogg" if path.endswith(".oga") else mimetypes.guess_type(path)[0]
    kind = files.sniff(data, guess or "")
    if kind is None or kind not in files.upload_types(rt):
        raise ProblemError(415, "unsupported_media_type", "files of this type are not accepted")
    stored = await files.store_bytes(
        session, rt, org_id=org_id, product=product, name=shown, content_type=kind, data=data
    )
    row.files = {**row.files, key: stored.id}
    return stored
