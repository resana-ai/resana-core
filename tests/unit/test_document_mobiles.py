import pytest

from resana_core.services import documents
from resana_core.services.documents import contact_fields


@pytest.mark.parametrize(
    "value",
    [
        "+98 912 345 6789",
        "۰۰۹۸۹۱۲۳۴۵۶۷۸۹",
        "09123456789",
        "۰۹۱۲ ۳۴۵۶۷۸۹",
        "912-345-6789",
        "989123456789+",
        "۹۸ ۹۱۲ ۳۴۵ ۶۷۸۹ +",
    ],
)
def test_whole_mobile_numbers_include_rtl_country_markers(value: str) -> None:
    fields = contact_fields([f"تماس: {value}\nآدرس: اصفهان"])
    assert fields["phone"]["value"] == "+989123456789"


@pytest.mark.parametrize(
    "value",
    [
        "123091234567890",
        "1239123456789",
        "091234567890",
        "9123456789@example.org",
        "order-55509123456789",
        "912\n3456789",
        "+44 912 345 6789",
        "9123456789+",
    ],
)
def test_no_substrings_of_ids_emails_or_other_country_numbers(value: str) -> None:
    assert "phone" not in contact_fields([value])


def test_two_trailing_plus_numbers_do_not_collapse_into_one_contact() -> None:
    first = contact_fields(["989000000172+"])
    second = contact_fields(["989000000136+"])
    assert first["phone"]["value"] == "+989000000172"
    assert second["phone"]["value"] == "+989000000136"


def test_layout_mobile_requires_visible_full_digit_run_on_the_same_page() -> None:
    number = "۰۹۱۲۳۴۵۶۷۸۹"
    data = documents._render_pdf(f'<html lang="fa"><body><p dir="ltr">{number}</p></body></html>')
    assert documents._layout_phone(data, [number[::-1]]) == "+989123456789"
    assert documents._layout_phone(data, [number]) is None
    assert documents._layout_phone(data, ["۱" + number[::-1]]) is None
    assert documents._layout_phone(data, [number[::-1] + "@example.org"]) is None
    assert documents._layout_phone(data, [number[::-1], number[::-1]]) is None
    assert documents._layout_phone(data, ["", number[::-1]]) is None
    assert documents._layout_phone(data, ["۵" + number[::-1][1:]]) is None
    assert documents._layout_phone(data, ["98765432190"]) is None
    assert documents._layout_phone(data, ["۰۹۱۲۳۴۵۶۷۹۰"]) is None
    assert documents._layout_phone(b"invalid", [number[::-1]]) is None
    assert documents._layout_phone(b"a" * (10 * 1024 * 1024 + 1), [number[::-1]]) is None
    assert documents._pdf_images(data)[0].startswith(b"\x89PNG")


def test_ambiguous_second_reader_cannot_invent_or_replace_a_contact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phone = "۰۹۱۲۳۴۵۶۷۸۹"
    for layout in (phone + "\n" + phone, phone + "۹", "پلاک " + phone, phone[::-1], ""):
        monkeypatch.setattr(documents, "_layout_text", lambda _data, _index, page=layout: page)
        assert documents._layout_phone(b"pdf", [phone[::-1]]) is None


@pytest.mark.parametrize(
    "raw",
    [
        "۰۹۱۲۳۴۵۶۷۹۰",
        "٠٩١٢٣٤٥٦٧٩٠",
        "۰۹١۲ ۳۴۵ ۶۷۹۰",
        "۰۹۱۲-۳۴۵-۶۷۹۰",
    ],
)
def test_bidirectional_mobile_is_a_review_candidate_without_guessing(raw: str) -> None:
    fields = contact_fields(["سابقه کاری", f"تماس: {raw}"])
    assert fields["phone"] == {"value": "+989123456790", "source": "pattern", "confidence": 0.6}
    assert contact_fields(["۰۹۷۶۵۴۳۲۱۹۰"])["phone"]["confidence"] == 0.6


@pytest.mark.parametrize(
    "raw",
    [
        "09123456790",  # Latin number
        "۰۹۱۲۳۴۳۲۱۹۰",  # same digits both ways
        "۰۹۱۲۳۴۵۶۷۸۹",  # one direction only
        "۹۸۹۱۲۳۴۵۶۷۹۰+",  # international
        "+۹۸ ۹۱۲ ۳۴۵ ۶۷۹۰",
    ],
)
def test_unambiguous_mobile_keeps_pattern_confidence(raw: str) -> None:
    assert contact_fields([raw])["phone"]["confidence"] == 0.95


def test_other_bidirectional_number_does_not_reduce_first_contact_confidence() -> None:
    result = contact_fields(["۰۹۱۲۳۴۵۶۷۸۹", "۰۹۱۲۳۴۵۶۷۹۰"])
    assert result["phone"]["value"] == "+989123456789"
    assert result["phone"]["confidence"] == 0.95
