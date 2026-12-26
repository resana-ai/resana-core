"""The copy of a person's data names every place in Core that keeps something about them."""

import re

from sqlalchemy.dialects import postgresql

from resana_core.db import Base
from resana_core.services import own_data

LEFT_OUT = {
    # secrets and technical rows of a sign-in, without content
    "auth_codes", "refresh_tokens", "one_time_codes",
    # moves of a file or a record between products; the product's own export has the content
    "handoffs", "hire_records",
    # Core's queue of buttons in a chat, gone within hours
    "chat_actions",
    # the request for this copy itself; the page lists them
    "dsr_requests",
    # a call: the product that held it exports it (Sohbat, Kadr, Vaght)
    "realtime_participants",
    # a booking at Zoom, sealed; the product that made it exports the meeting
    "zoom_bookings",
}  # fmt: skip


def test_every_table_about_a_person_is_in_the_copy_or_named_here() -> None:
    about = {
        table.name
        for table in Base.metadata.tables.values()
        if any(c.name in ("user_id", "owner_user_id") for c in table.columns)
    }
    queries = [
        str(q.compile(dialect=postgresql.dialect()))  # type: ignore[no-untyped-call]
        for q in own_data._parts("usr_1").values()
    ]
    used = {name for q in queries for name in re.findall(r"platform\.(\w+)", q)}
    assert about - used == LEFT_OUT


def test_no_secret_is_in_the_copy() -> None:
    for name, query in own_data._parts("usr_1").items():
        for column in query.selected_columns:
            assert not re.search(
                r"hash|secret|token|sealed|embedding|storage_key|review_plan|assignee",
                str(column.key),
            ), (name, column.key)
