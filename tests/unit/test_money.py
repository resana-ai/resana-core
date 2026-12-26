from resana_core.kit.money import amounts, spoken


def test_amounts_are_written_out() -> None:
    assert spoken(25_000_000, "fa") == "۲۵ میلیون"
    assert spoken(25_500_000, "fa") == "۲۵ میلیون و ۵۰۰ هزار"
    assert spoken(1_200_000_000, "en") == "1 billion 200 million"
    assert spoken(25, "fa") == "۲۵"
    assert spoken(0, "en") == "0"


def test_a_card_says_the_amount_with_its_unit() -> None:
    said = amounts({"title": "پشتیبان", "salary_min_toman": 25, "salary_max_toman": 35_000_000})
    assert [(a["field"], a["fa"]) for a in said] == [
        ("salary_min_toman", "۲۵ تومان"),
        ("salary_max_toman", "۳۵ میلیون تومان"),
    ]


def test_nested_amounts_take_the_unit_beside_them() -> None:
    said = amounts({"offer": {"salary": {"min": "90,000,000", "max": 10**8, "currency": "IRR"}}})
    assert [(a["field"], a["name"], a["en"]) for a in said] == [
        ("offer", "offer.salary.min", "90 million rial"),
        ("offer", "offer.salary.max", "100 million rial"),
    ]


def test_a_missing_unit_is_said_and_other_numbers_are_left_alone() -> None:
    assert amounts({"salary": 950})[0]["en"] == "950 (no currency given)"
    assert amounts({"salaryMinToman": 40_000_000})[0]["en"] == "40 million toman"
    assert amounts({"salary_visible": True, "count": 3, "payload": 5, "feedback": 4}) == []
    assert amounts({"pay_period": "month", "offer_id": "7"}) == []
