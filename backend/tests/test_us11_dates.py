"""US-11 B14/B15: dates in answers are verified against tool output; prompt forbids UI invention."""

from travel.services.assistant import SYSTEM_PROMPT, unverified_dates

TOOLS = (
    '{"startsOn": "2031-02-10", "endsOn": "2031-02-12", '
    '"checkIn": "2031-02-10T15:00:00Z", "checkOut": "2031-02-12T11:00:00Z"}'
)


def test_correct_iso_and_written_dates_pass() -> None:
    answer = "Stay 2031-02-10 to 2031-02-12 (10 Feb 2031 - Feb 12, 2031)."
    assert unverified_dates(answer, TOOLS) == []


def test_malformed_year_in_written_date_is_flagged() -> None:
    assert unverified_dates("Lisbon, Feb 10 to Feb 12 20231.", TOOLS) == ["Feb 12 20231"]


def test_malformed_iso_date_is_flagged() -> None:
    assert unverified_dates("Search from 20231-02-10 to 2031-02-12.", TOOLS) == ["20231-02-10"]


def test_date_not_in_tool_output_is_flagged() -> None:
    assert unverified_dates("Arrive 2031-02-11.", TOOLS) == ["2031-02-11"]
    assert unverified_dates("Arrive on 11 Feb 2032.", TOOLS) == ["11 Feb 2032"]


def test_no_dates_no_flags_and_no_tool_data_means_flagged() -> None:
    assert unverified_dates("Nothing to report.", TOOLS) == []
    assert unverified_dates("It is on 2031-02-10.", "") == ["2031-02-10"]


def test_system_prompt_forbids_ui_invention_and_requires_exact_dates() -> None:
    p = SYSTEM_PROMPT.lower()
    assert "copy dates exactly" in p
    assert "do not describe screens" in p
    assert "ask the user for it instead of guessing" in p


def test_dates_inside_timestamps_count_as_known() -> None:
    only_timestamps = '{"checkIn": "2031-02-10T15:00:00Z"}'
    assert unverified_dates("Check-in on 2031-02-10, 10 Feb 2031.", only_timestamps) == []
