"""Parsing catalog entries (pure functions): the shapes OpenRouter's two listings use."""

from resana_core.ai.catalog import Catalog, parse_entries, parse_entry


def test_modalities_may_be_names_or_objects() -> None:
    chat = parse_entry(
        {
            "id": "vendor/chat:free",
            "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
            "supported_parameters": ["tools", "response_format"],
        },
        "chat",
    )
    assert chat.input_modalities == {"text", "image"}
    assert chat.parameters == {"tools", "response_format"}
    embedding = parse_entry(
        {
            "id": "vendor/embed",
            "architecture": {"input_modalities": ["text"], "output_modalities": ["embeddings"]},
            "input_modalities": [
                {"type": "text", "supported_inputs": {"max_context_length": {"value": 512}}}
            ],
            "output_modalities": [{"type": "embeddings", "supported_parameters": {}}],
            "supported_parameters": [],
        },
        "embedding",
    )
    assert embedding.input_modalities == {"text"}
    assert embedding.output_modalities == {"embeddings"}
    assert embedding.kind == "embedding"


def test_a_malformed_entry_is_left_out_not_fatal() -> None:
    models = parse_entries(
        [
            {"id": "vendor/good:free"},
            {"name": "no id"},
            {"id": "vendor/bad", "context_length": "lots"},
            "not an object",
        ],
        "chat",
    )
    assert [m.id for m in models] == ["vendor/good:free"]


def test_openrouter_snapshot_does_not_silently_produce_an_empty_catalog() -> None:
    raw = {"id": "vendor/assistant:free", "supported_parameters": ["tools"]}
    snapshot = Catalog.from_payload({"data": [raw]}, source="seed")
    assert [model.id for model in snapshot.chat()] == ["vendor/assistant:free"]
    assert snapshot.chat()[0].tools
    # The explicit, curated list has precedence even when deliberately empty.
    curated = Catalog.from_payload({"models": [], "data": [raw]}, source="seed")
    assert not curated.models


def test_a_metered_listing_is_never_eligible_for_a_free_only_route() -> None:
    for name in ("prompt", "completion", "request"):
        model = parse_entry({"id": "vendor/chat:free", "pricing": {name: "0.0001"}})
        assert not model.free


def test_free_requires_explicit_zero_prices_in_the_listing() -> None:
    zero = {"prompt": "0", "completion": "0.00"}
    for rates in (
        {},
        {"completion": "0"},
        {"prompt": "0"},
        {**zero, "completion": False},
        {**zero, "image": "1e-350"},
        {**zero, "cache": None},
        {**zero, "request": "NaN"},
        {**zero, "request": "not supplied"},
    ):
        assert not parse_entry({"id": "example/text:free", "pricing": rates}).free
    assert parse_entry({"id": "example/text:free", "pricing": {**zero, "request": 0}}).free
    assert not parse_entry({"id": "example/text", "pricing": zero}).free
