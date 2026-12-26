"""Pure rules of the realtime module, called directly: states, grants, consent, scripts,
protected-attribute screening, summary sanitising and LiveKit token grants."""

import secrets
from datetime import UTC, datetime, timedelta

import pytest
from livekit import api as lk
from pydantic import SecretStr, ValidationError

from resana_core.realtime import rules
from resana_core.realtime.config import RealtimeSettings
from resana_core.realtime.livekit import (
    ATTR_ROLE,
    WebhookRejectedError,
    participant_token,
    verify_webhook,
)
from resana_core.realtime.service import consent_texts, consent_version, sanitize_summary


def test_state_machine_moves_forward_and_terminal_states_absorb_late_events() -> None:
    assert rules.transition("created", "joined") == "live"
    assert rules.transition("live", "joined") == "live"
    assert rules.transition("live", "end") == "ended"
    assert rules.transition("live", "room_finished") == "ended"
    assert rules.transition("live", "time_limit") == "ended"
    assert rules.transition("created", "end") == "cancelled"
    assert rules.transition("created", "expire") == "expired"
    assert rules.transition("created", "time_limit") == "expired"
    # an agent alone in the room, or a failed connect, does not burn the session
    assert rules.transition("created", "room_finished") == "created"
    for terminal in rules.TERMINAL:
        for event in ("joined", "end", "room_finished", "time_limit", "expire"):
            assert rules.transition(terminal, event) == terminal
    with pytest.raises(rules.TransitionError):
        rules.transition("live", "expire")
    assert rules.is_open("live")
    assert not rules.is_open("ended")


def test_minutes_round_up_and_nobody_joining_costs_nothing() -> None:
    start = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
    assert rules.duration_seconds(start, start + timedelta(seconds=61)) == 61
    assert rules.duration_seconds(start, start + timedelta(milliseconds=300)) == 1
    assert rules.duration_seconds(None, start) == 0
    assert rules.duration_seconds(start, start - timedelta(seconds=5)) == 0
    assert rules.billable_minutes(0) == 0
    assert rules.billable_minutes(1) == 1
    assert rules.billable_minutes(60) == 1
    assert rules.billable_minutes(61) == 2
    assert rules.deadline(start, 600, 60) == start + timedelta(seconds=660)


def test_grants_follow_least_privilege() -> None:
    screening = rules.grant_for("voice_screening", "candidate")
    assert screening.sources == ("microphone",)
    assert not screening.can_publish_data
    observer = rules.grant_for("interview", "observer")
    assert not observer.can_publish
    assert observer.sources == ()
    assert observer.can_subscribe
    call = rules.grant_for("call", "candidate")
    assert set(call.sources) == {"camera", "microphone"}
    interviewer = rules.grant_for("interview", "interviewer")
    assert "screen_share" in interviewer.sources
    with pytest.raises(ValueError, match="not allowed"):
        rules.grant_for("voice_screening", "host")
    with pytest.raises(ValueError, match="not allowed"):
        rules.grant_for("call", "observer")
    assert rules.max_participants("voice_screening", 1) == 3
    assert rules.max_participants("interview", 4) == 6


def test_consent_rules_gate_joining_recording_and_transcription() -> None:
    yes = {"granted": True, "at": "2026-12-07T10:00:00Z"}
    revoked = {"granted": True, "revoked_at": "2026-12-07T10:05:00Z"}
    assert rules.consented({"recording": yes}, "recording")
    assert not rules.consented({"recording": revoked}, "recording")
    assert not rules.consented({"recording": {"granted": False}}, "recording")
    assert not rules.consented({}, "ai_processing")

    assert rules.missing_consents("voice_screening", "screening", "candidate", {}) == [
        "ai_processing"
    ]
    assert (
        rules.missing_consents("voice_screening", "screening", "candidate", {"ai_processing": yes})
        == []
    )
    assert rules.missing_consents("interview", "notes", "candidate", {}) == []

    agent = rules.Presence("agent", False, False)
    host = rules.Presence("host", True, True)
    candidate_yes = rules.Presence("candidate", True, True)
    candidate_no = rules.Presence("candidate", False, True)
    assert not rules.recording_allowed("off", [host, candidate_yes])
    assert rules.recording_allowed("audio", [agent, host, candidate_yes])
    assert not rules.recording_allowed("audio", [agent, host, candidate_no])
    assert not rules.recording_allowed("audio", [agent])
    assert not rules.recording_allowed("audio", [])

    assert rules.transcribable("notes", candidate_yes)
    assert not rules.transcribable("none", candidate_yes)
    assert not rules.transcribable("notes", rules.Presence("candidate", True, False))


@pytest.mark.parametrize(
    "question",
    [
        "How old are you?",
        "What is your date of birth?",
        "Are you married?",
        "What is your religion?",
        "Are you pregnant or planning to have children?",
        "چند سالته؟",
        "سن شما چقدر است؟",
        "متاهل هستید؟",
        "دین شما چیست؟",
        "بچه دار هستید؟",
    ],
)
def test_protected_attribute_questions_are_refused(question: str) -> None:
    assert rules.sensitive_topic(question), question


@pytest.mark.parametrize(
    "question",
    [
        "How many years of experience do you have with forklifts?",
        "Do you have experience working with children in a daycare?",
        "Can you work night shifts?",
        "چند سال سابقه کار دارید؟",
        "چند ساله سابقه داری؟",
        "می‌توانید بارهای سنگین جابه‌جا کنید؟",
        "گواهینامه پایه یک دارید؟",
    ],
)
def test_ordinary_job_questions_pass(question: str) -> None:
    assert not rules.sensitive_topic(question), question


def test_fold_normalises_arabic_letters_digits_and_zwnj() -> None:
    assert rules.fold("مي‌خواهم  كار ") == "می خواهم کار"
    assert rules.fold("ۀ ة") == "ه ه"


def test_script_validation() -> None:
    script = rules.validate_script(
        {
            "intro": "This short call covers three questions about the warehouse job.",
            "questions": [
                {"id": "shift", "text": "Can you work night shifts?", "type": "yes_no"},
                {
                    "id": "licence",
                    "text": "Which forklift licence do you hold?",
                    "type": "choice",
                    "options": ["none", "counterbalance", "reach truck"],
                },
                {
                    "id": "years",
                    "text": "How many years have you driven forklifts?",
                    "type": "number",
                },
            ],
        },
        kind="voice_screening",
        locale="en",
    )
    assert script["language"] == "en"
    assert [q["id"] for q in script["questions"]] == ["shift", "licence", "years"]
    assert rules.validate_script(None, kind="interview", locale="fa") == {}

    with pytest.raises(ValueError, match="needs a script"):
        rules.validate_script(None, kind="voice_screening", locale="fa")
    with pytest.raises(ValueError, match="only voice_screening"):
        rules.validate_script({"questions": []}, kind="call", locale="fa")
    with pytest.raises(ValidationError, match="protected attribute"):
        rules.validate_script(
            {"questions": [{"id": "age", "text": "How old are you?"}]},
            kind="voice_screening",
            locale="en",
        )
    with pytest.raises(ValidationError, match="unique"):
        rules.validate_script(
            {
                "questions": [
                    {"id": "a", "text": "Question one?"},
                    {"id": "a", "text": "Question two?"},
                ]
            },
            kind="voice_screening",
            locale="en",
        )
    with pytest.raises(ValidationError, match="two options"):
        rules.validate_script(
            {"questions": [{"id": "a", "text": "Pick one", "type": "choice", "options": ["x"]}]},
            kind="voice_screening",
            locale="en",
        )
    with pytest.raises(ValidationError):
        rules.validate_script(
            {"questions": [{"id": f"q{i}", "text": f"Question {i}?"} for i in range(11)]},
            kind="voice_screening",
            locale="en",
        )
    persian = rules.validate_script(
        {"questions": [{"id": "shift", "text": "می‌توانید شیفت شب کار کنید؟", "type": "yes_no"}]},
        kind="voice_screening",
        locale="fa",
    )
    assert persian["language"] == "fa"


def test_summaries_keep_only_real_quotes_and_never_decide() -> None:
    corpus = rules.fold("Yes, I can work nights. I have driven a reach truck for four years.")
    summary = {
        "answers": [
            {
                "question_id": "shift",
                "status": "answered",
                "answer": "yes",
                "evidence": ["I can work nights", "I love night shifts"],
            },
            {"question_id": "years", "status": "answered", "evidence": ["ten years"]},
        ],
        "recommendation": "hire",
        "Score": 9,
        "highlights": ["Experienced driver"],
    }
    clean, dropped = sanitize_summary(summary, corpus)
    assert "recommendation" not in clean
    assert "Score" not in clean
    assert clean["answers"][0]["evidence"] == ["I can work nights"]
    assert clean["answers"][1]["evidence"] == []
    assert clean["answers"][1]["status"] == "unclear"
    assert clean["highlights"] == ["Experienced driver"]
    assert dropped == 4


def test_consent_copy_comes_from_locales_in_both_languages() -> None:
    texts = consent_texts(45)
    assert set(texts) == {"recording", "ai_processing"}
    assert "45" in texts["recording"]["en"]
    assert "45" in texts["recording"]["fa"].translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    assert texts["ai_processing"]["fa"] != texts["ai_processing"]["en"]
    assert consent_version().startswith("realtime-")
    assert len(consent_version()) == 21


def _settings() -> RealtimeSettings:
    return RealtimeSettings(
        livekit_url="http://livekit.invalid:7880",
        livekit_api_key=secrets.token_hex(6),
        livekit_api_secret=SecretStr(secrets.token_urlsafe(32)),
        livekit_token_ttl_seconds=300,
    )


def test_participant_tokens_carry_only_the_role_grants() -> None:
    cfg = _settings()
    token = participant_token(
        cfg,
        room="fori-voice-screening-rts1",
        identity="rtp_1",
        name="Sara",
        grant=rules.grant_for("voice_screening", "candidate"),
        attributes={ATTR_ROLE: "candidate"},
    )
    assert cfg.livekit_api_secret is not None
    claims = lk.TokenVerifier(
        cfg.livekit_api_key, cfg.livekit_api_secret.get_secret_value()
    ).verify(token)
    video = claims.video
    assert video is not None
    assert video.room == "fori-voice-screening-rts1"
    assert video.room_join
    assert not video.room_create
    assert not video.room_admin
    assert not video.room_list
    assert not video.room_record
    assert not video.can_update_own_metadata
    assert video.can_publish_sources == ["microphone"]
    assert not video.can_publish_data
    assert claims.identity == "rtp_1"
    assert claims.attributes == {ATTR_ROLE: "candidate"}


def test_webhooks_without_a_valid_signature_are_rejected() -> None:
    cfg = _settings()
    body = b'{"event":"room_started","room":{"name":"x"}}'
    with pytest.raises(WebhookRejectedError, match="missing"):
        verify_webhook(cfg, body, "")
    with pytest.raises(WebhookRejectedError, match="invalid signature"):
        verify_webhook(cfg, body, "Bearer not-a-jwt")
    # a token from another LiveKit deployment (different secret) is refused
    foreign = lk.AccessToken(cfg.livekit_api_key, secrets.token_urlsafe(32)).to_jwt()
    with pytest.raises(WebhookRejectedError, match="invalid signature"):
        verify_webhook(cfg, body, f"Bearer {foreign}")
    # signed by this deployment but not over this body
    assert cfg.livekit_api_secret is not None
    unrelated = lk.AccessToken(
        cfg.livekit_api_key, cfg.livekit_api_secret.get_secret_value()
    ).to_jwt()
    with pytest.raises(WebhookRejectedError, match="hash"):
        verify_webhook(cfg, body, f"Bearer {unrelated}")
