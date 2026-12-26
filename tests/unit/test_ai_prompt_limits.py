"""A free-model profile applies only to an operator-selected registered prompt."""

from typing import Any

import pytest
from pydantic import ValidationError

from resana_core.ai.config import AiLayerSettings
from resana_core.api.v1_ai import ChatIn, CompletionIn

MODEL = "recursive/flint-v1.1:free"
CASE = "prompts/kadr/field_writer"


def profile(**changes: Any) -> AiLayerSettings:
    config = {
        "ai_model_allow": [MODEL],
        "ai_prompt_completion_limits": {MODEL: {CASE: 3072}},
        **changes,
    }
    return AiLayerSettings.model_validate(config)


def test_registered_default_is_preserved_without_an_exact_opt_in() -> None:
    assert AiLayerSettings().prompt_limit(CASE, "smart", 1200) == 1200
    settings = profile()
    assert settings.prompt_limit(CASE, "smart", 1200) == 3072
    assert settings.prompt_limit(CASE, "fast", 1200) == 3072
    assert settings.prompt_limit(CASE + "_v2", "smart", 1200) == 1200
    assert settings.prompt_limit(CASE, "reasoning", 1200) == 1200
    assert settings.prompt_limit(CASE, "vision", 1200) == 1200


@pytest.mark.parametrize(
    "change",
    [
        {"ai_model_allow": []},
        {"ai_model_allow": [MODEL, "other/model:free"]},
        {"ai_model_allow": ["other/model:free"]},
        {"ai_model_allow": ["paid"], "ai_prompt_completion_limits": {"paid": {CASE: 2048}}},
        {"ai_openrouter_data_collection": "allow"},
        {"ai_openrouter_fallback_models": True},
        {"ai_free_models_only": False},
    ],
)
def test_profile_cannot_apply_to_another_route(change: dict[str, Any]) -> None:
    assert profile(**change).prompt_limit(CASE, "smart", 1200) == 1200


def test_caller_can_always_reduce_the_limit() -> None:
    assert profile().prompt_limit(CASE, "smart", 1200, 150) == 150
    assert profile().prompt_limit(CASE, "smart", 1200, 5000) == 3072
    assert AiLayerSettings().prompt_limit(CASE, "smart", 1200, 5000) == 1200
    assert AiLayerSettings().prompt_limit(CASE, "smart", 1200, 150) == 150


@pytest.mark.parametrize("invalid_limit", [True, -1, 0, "10", 4097, 3.5])
def test_deployment_profile_has_a_bounded_integer_limit(invalid_limit: Any) -> None:
    with pytest.raises(ValidationError):
        profile(ai_prompt_completion_limits={MODEL: {CASE: invalid_limit}})


@pytest.mark.parametrize(
    ("original", "alternate", "expected"),
    [(None, None, None), (80, None, 80), (None, 100, 100), (100, 50, 50), (25, 60, 25)],
)
def test_chat_completion_limit_respects_both_fields(
    original: int | None, alternate: int | None, expected: int | None
) -> None:
    chat = ChatIn(prompt_id=CASE, max_tokens=original, max_completion_tokens=alternate)
    assert chat.completion_limit == expected
    assert profile().prompt_limit(CASE, "smart", 1200, chat.completion_limit) == (expected or 3072)


@pytest.mark.parametrize(
    ("original", "alternate", "expected"),
    [(None, None, None), (80, None, 80), (None, 100, 100), (100, 50, 50), (25, 60, 25)],
)
def test_text_completion_uses_the_same_ceiling(
    original: int | None, alternate: int | None, expected: int | None
) -> None:
    body = CompletionIn(
        prompt="fori.ad_polish", max_tokens=original, max_completion_tokens=alternate
    )
    assert body.completion_limit == expected


@pytest.mark.parametrize("field", ["max_tokens", "max_completion_tokens"])
@pytest.mark.parametrize("value", [-1, 0, 200_001])
def test_text_completion_rejects_out_of_range_limits(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        CompletionIn.model_validate({"prompt": "fori.ad_polish", field: value})


def test_long_output_profile_is_opt_in_and_preserves_stricter_callers() -> None:
    settings = profile(
        ai_prompt_completion_limits={MODEL: {CASE: 8192}},
        ai_prompt_reasoning_tokens={MODEL: 128},
    )
    assert settings.prompt_limit(CASE, "smart", 1200) == 8192
    assert settings.prompt_limit(CASE, "smart", 1200, 2048) == 2048
    assert settings.prompt_limit(CASE, "fast", 1200, 9000) == 8192
    assert settings.prompt_limit(CASE + "_other", "smart", 1200) == 1200
    assert settings.prompt_limit(CASE, "reasoning", 1200) == 1200


@pytest.mark.parametrize(
    "change",
    [
        {"ai_prompt_reasoning_tokens": {MODEL: 0}},
        {"ai_prompt_reasoning_tokens": {"other/model:free": 128}},
        {"ai_model_allow": [MODEL, "other/model:free"]},
        {"ai_openrouter_data_collection": "allow"},
        {"ai_openrouter_fallback_models": True},
        {"ai_free_models_only": False},
        {"ai_prompt_completion_limits": {MODEL: {CASE: 8193}}},
        {"ai_prompt_completion_limits": {MODEL: {"chat": 8192}}},
        {"ai_prompt_completion_limits": {"other/model:free": {CASE: 8192}}},
    ],
)
def test_long_output_requires_a_private_reasoning_profile(change: dict[str, Any]) -> None:
    overrides = {
        "ai_prompt_completion_limits": {MODEL: {CASE: 8192}},
        "ai_prompt_reasoning_tokens": {MODEL: 128},
    }
    with pytest.raises(ValidationError):
        profile(**(overrides | change))
