"""Which files an update names, and how a long reply is cut."""

from resana_core.services import bot_files, bot_replies


def test_files_of_an_update_are_kept_as_hashes() -> None:
    update = {
        "update_id": 1,
        "message": {
            "voice": {"file_id": "voice-1", "duration": 3},
            "photo": [{"file_id": "small"}, {"file_id": "large"}],
            "reply_to_message": {"document": {"file_id": "older"}},
        },
        "callback_query": {"message": {"document": {"file_id": "not-sent-by-the-person"}}},
    }
    found = bot_files.named(update)
    assert set(found) == {bot_files.mark(x) for x in ("voice-1", "small", "large", "older")}
    assert "voice-1" not in str(found)
    assert bot_files.named({"message": {"text": "hi"}}) == {}


def test_a_long_reply_is_cut_at_the_end_of_a_paragraph() -> None:
    first, second = "الف " * 900, "ب " * 900
    assert bot_replies.split(f"{first.strip()}\n\n{second.strip()}") == [
        first.strip(),
        second.strip(),
    ]
    assert bot_replies.split("short") == ["short"]
    parts = bot_replies.split("x" * 9000)
    assert [len(p) for p in parts] == [4096, 4096, 808]
