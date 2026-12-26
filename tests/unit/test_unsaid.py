"""A yes covers what really happens: what the model left out is on the card, or is asked for."""

import pytest

from resana_core.errors import ProblemError
from resana_core.kit.links import path_id
from resana_core.mcp import unsaid

SCHEMA = {
    "type": "object",
    "properties": {
        "email": {"type": "string"},
        "visibility": {"type": "string", "enum": ["org", "-"], "default": "org"},
        "notify": {"type": "boolean", "default": False},
        "name": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None},
    },
    "required": ["email"],
}


def test_defaults_are_written_into_the_call_and_marked() -> None:
    args = {"email": "a@example.com", "notify": True}
    payload, left = unsaid.filled(SCHEMA, args)
    assert payload == {"email": "a@example.com", "notify": True, "visibility": "org"}
    assert left == [{"field": "visibility", "known": True}, {"field": "name", "known": False}]
    assert args == {"email": "a@example.com", "notify": True}  # the caller's own is not changed
    assert unsaid.filled(None, args) == (args, [])


def test_a_false_default_is_shown_too() -> None:
    payload, left = unsaid.filled(SCHEMA, {"email": "a@example.com", "visibility": "org"})
    assert payload["notify"] is False
    assert {"field": "notify", "known": True} in left


def test_a_placeholder_is_not_a_value() -> None:
    for nothing in ("?", "؟", "...", "N/A", "null", "None", " ? "):
        assert unsaid.said(SCHEMA, {"email": "a@example.com", "name": nothing}) == {
            "email": "a@example.com"
        }
    # a choice of the tool, an emptied field and a real name stay
    kept = {"visibility": "-", "name": "", "email": "مریم احمدی"}
    assert unsaid.said(SCHEMA, kept) == kept


def test_what_is_required_is_asked_for() -> None:
    assert unsaid.missing(SCHEMA, {}).startswith("email: needed")
    assert not unsaid.missing(SCHEMA, {"email": "a@example.com"})


def test_empty_text_is_not_given_unless_a_change_can_mean_it() -> None:
    schema = {
        "properties": {
            "mentor_id": {"type": "string"},
            "headline": {"type": "string"},
            "level": {"type": "string", "enum": ["low", "none"]},
            "limit": {"type": "integer"},
            "until": {"anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]},
            "filters": {"type": "object", "properties": {"city": {"type": "string"}}},
        }
    }
    empty = {"mentor_id": "", "headline": "", "level": "", "limit": None, "until": ""}
    assert unsaid.said(schema, empty, change=False) == {}
    assert unsaid.said(schema, empty) == {"headline": ""}  # "remove my headline"
    said = {"level": "none", "until": None, "filters": {"city": "null"}, "other": "?"}
    assert unsaid.said(schema, said, change=False) == {
        "level": "none", "until": None, "filters": {}, "other": "?",
    }  # fmt: skip


def test_the_inputs_that_ask_for_less_are_named() -> None:
    assert unsaid.narrowing(SCHEMA) == ("visibility", "notify", "name")
    assert unsaid.narrowing({"properties": {"id": {}}, "required": ["id"]}) == ("id",)
    assert unsaid.narrowing(None) == ()


IDS = {
    "properties": {
        "offering_id": {"type": "string"},
        "file_ids": {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}]},
        "prompt_id": {"type": "string", "pattern": "^[a-z]+(/[a-z]+)*$"},
        "note": {"type": "string"},
        "rows": {
            "type": "array",
            "items": {"type": "object", "properties": {"row_id": {"type": "string"}}},
        },
    }
}
BAD = ("../", "x/../../other", "%2e%2e%2f", "a/b", "a?b", "a#b", ".", "..", "a\\b", "a b", "a\n")


@pytest.mark.parametrize("bad", BAD)
def test_an_identifier_that_would_change_the_address_is_refused(bad: str) -> None:
    for args, named in (
        ({"offering_id": bad}, "offering_id:"),
        ({"file_ids": ["file_1", bad]}, "file_ids:"),
        ({"rows": [{"row_id": "r1"}, {"row_id": bad}]}, "rows.row_id:"),
    ):
        assert unsaid.strange(IDS, args).startswith(named)
    with pytest.raises(ProblemError) as caught:
        path_id(bad, "search_id")
    assert caught.value.status == 422
    assert unsaid.strange(IDS, {"note": bad}) == ""  # text is never looked at


def test_real_identifiers_and_text_pass() -> None:
    for good in ("job_06HASH4QD1", "3f0c-11", "city:12", "درس-۱", "v1.2"):
        assert unsaid.strange(IDS, {"offering_id": good, "file_ids": [good]}) == ""
    assert unsaid.strange(IDS, {"prompt_id": "hire/offer"}) == ""  # its own rule allows it
    assert unsaid.strange(IDS, {"prompt_id": "../offer"}).startswith("prompt_id:")
    assert unsaid.strange(IDS, {"offering_id": None, "file_ids": None}) == ""
    assert unsaid.strange(None, {"offering_id": "../x"}) == ""
    assert path_id("srch_06HASH", "search_id") == "srch_06HASH"
