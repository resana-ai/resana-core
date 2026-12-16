"""Buttons Core put under a message for one person: each works once, for them, where it was shown."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from resana_core.db import Base, jsonb_dict


class ChatAction(Base):
    __tablename__ = "chat_actions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # random, in the button itself
    group_id: Mapped[str] = mapped_column(String(40), index=True)  # one press ends its neighbours
    user_id: Mapped[str] = mapped_column(String(40), index=True)
    place: Mapped[str] = mapped_column(String(60))  # "telegram:<chat>", "bale:<chat>" or "core"
    kind: Mapped[str] = mapped_column(String(30))
    target: Mapped[str] = mapped_column(String(80))
    choice: Mapped[str] = mapped_column(String(30))
    data: Mapped[dict[str, Any]] = jsonb_dict()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
