"""Test del parser ICS: ricorrenze, eccezioni, fusi e limiti dichiarati."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from kindle_dashboard.exceptions import SourceError
from kindle_dashboard.sources import calendar


def window(read_fixture, tz, start: datetime, days: int = 7, limit: int = 10):
    return calendar.parse_events(
        read_fixture("calendar.ics"),
        start=start,
        end=start + timedelta(days=days),
        tz=tz,
        limit=limit,
    )


def test_events_inside_window_are_sorted(read_fixture, rome):
    start = datetime(2026, 10, 31, 17, 0, tzinfo=rome)

    events = window(read_fixture, rome, start)

    assert [event.summary for event in events] == [
        "Palestra",
        "Ponte di Ognissanti",
        "Standup UTC",
        "Cena settimanale con gli amici",
        "Cena spostata",
    ]
    assert events[0].start.strftime("%d/%m %H:%M") == "31/10 18:00"
    assert events[1].all_day is True
    assert events[1].start.hour == 0
    assert events[2].start.strftime("%H:%M") == "09:30"


def test_weekly_recurrence_honours_count_and_exdate(read_fixture, rome):
    start = datetime(2026, 10, 26, 0, 0, tzinfo=rome)

    events = window(read_fixture, rome, start, days=4)

    # 26/10 incluso, 28/10 escluso da EXDATE, 02/11 fuori finestra.
    assert [event.summary for event in events] == ["Cena settimanale con gli amici"]


def test_moved_occurrence_replaces_original_and_cancelled_is_dropped(read_fixture, rome):
    start = datetime(2026, 11, 2, 0, 0, tzinfo=rome)

    events = window(read_fixture, rome, start, days=1)

    # L'occorrenza del 02/11 è stata spostata al 04/11, l'evento annullato non compare.
    assert [event.summary for event in events] == ["Standup UTC"]


def test_all_day_event_of_today_survives_a_window_started_later(read_fixture, rome):
    """Il pannello passa `start=adesso`, ma un evento «tutto il giorno» comincia a mezzanotte: con il
    confronto a istanti spariva dalle 00:01 in poi, cioè proprio nel giorno in cui serve (visto sul
    pannello il 2026-12-03). Nel fixture l'evento all-day è il 01/11 e gli altri test partono dal
    31/10 17:00, quando è ancora nel futuro: il caso «oggi» non era coperto.
    """
    start = datetime(2026, 11, 1, 17, 0, tzinfo=rome)

    events = window(read_fixture, rome, start, days=7)

    assert "Ponte di Ognissanti" in [event.summary for event in events]


def test_all_day_event_of_yesterday_stays_out(read_fixture, rome):
    """La regola per data non deve riaprire il passato: l'all-day di ieri resta fuori finestra."""
    start = datetime(2026, 11, 2, 9, 0, tzinfo=rome)

    events = window(read_fixture, rome, start, days=7)

    assert "Ponte di Ognissanti" not in [event.summary for event in events]


def test_recurring_all_day_event_of_today_is_included(rome):
    """Stessa regola sulle ricorrenze: il candidato all-day di oggi entra anche a finestra iniziata."""
    text = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "BEGIN:VEVENT",
            "DTSTART;VALUE=DATE:20261103",
            "SUMMARY:Raccolta",
            "RRULE:FREQ=DAILY;COUNT=1",
            "UID:evt-allday-recurring",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )
    start = datetime(2026, 11, 3, 12, 30, tzinfo=rome)

    events = calendar.parse_events(text, start=start, end=start + timedelta(days=1), tz=rome, limit=5)

    assert [event.summary for event in events] == ["Raccolta"]
    assert events[0].start.date() == date(2026, 11, 3)
    assert events[0].all_day is True


def test_limit_is_respected(read_fixture, rome):
    start = datetime(2026, 10, 31, 17, 0, tzinfo=rome)

    assert len(window(read_fixture, rome, start, limit=2)) == 2


def test_google_embed_url_gives_a_readable_error():
    embed = "https://calendar.google.com/calendar/embed?src=abc%40group.calendar.google.com"

    with pytest.raises(SourceError, match=r"pagina embed"):
        calendar.fetch_payload(embed)


def test_unknown_tzid_falls_back_to_panel_timezone(rome):
    text = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "BEGIN:VEVENT",
            "DTSTART;TZID=Not/AZone:20261102T101500",
            "SUMMARY:Fuso sconosciuto",
            "UID:evt-x",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )
    start = datetime(2026, 11, 2, 0, 0, tzinfo=rome)

    events = calendar.parse_events(text, start=start, end=start + timedelta(days=1), tz=rome, limit=5)

    assert events[0].start.strftime("%H:%M") == "10:15"
