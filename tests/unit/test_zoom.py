"""Never pass through host control URLs or data belonging to another meeting."""

import pytest

from resana_core.errors import ProblemError
from resana_core.providers.zoom import public_info


@pytest.mark.parametrize(
    "url",
    [
        "https://zoom.us.evil.example/j/123456789",
        "https://zoom.us/j/123456789?zak=token",
        "https://zoom.us/j/123456789?pwd=foo&redirect=test",
        "https://zoom.us/j/123456781",
        "https://zoom.us@invalid.example/j/123456789",
        "http://zoom.us/j/123456789",
        "https://zoom.us/s/123456789",
    ],
)
def test_zoom_rejects_invalid_join_url(url: str) -> None:
    with pytest.raises(ProblemError):
        public_info(
            {"host_id": "host", "type": 2, "topic": "topic", "id": 123456789, "join_url": url},
            "host",
            "topic",
        )
