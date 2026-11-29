import datetime as dt

import pytest

from coco_server import cron

UTC = dt.timezone.utc
AMS = "Europe/Amsterdam"


def local(times, tz=AMS):
    return [t.astimezone(cron.zone(tz)).strftime("%a %Y-%m-%d %H:%M") for t in times]


def after(y, m, d, h=0, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=UTC)


def test_cron_fields_and_names():
    assert local(cron.upcoming("*/15 9-17 * * mon-fri", AMS, 3, after(2026, 11, 29, 11))) == [
        "Mon 2026-11-30 09:00", "Mon 2026-11-30 09:15", "Mon 2026-11-30 09:30"]
    assert local(cron.upcoming("0 9 1 jan,jul *", AMS, 2, after(2026, 11, 29))) == [
        "Fri 2027-01-01 09:00", "Thu 2027-07-01 09:00"]
    assert local(cron.upcoming("0 0 * * 7", "UTC", 1, after(2026, 11, 29, 1)), "UTC") == ["Sun 2026-12-06 00:00"]
    assert local(cron.upcoming("10-20/5 * * * *", "UTC", 3, after(2026, 1, 1)), "UTC") == [
        "Thu 2026-01-01 00:10", "Thu 2026-01-01 00:15", "Thu 2026-01-01 00:20"]


def test_day_of_month_or_day_of_week():
    # both restricted: either matches (classic cron)
    assert local(cron.upcoming("0 0 13 * fri", "UTC", 3, after(2026, 11, 29)), "UTC") == [
        "Fri 2026-12-04 00:00", "Fri 2026-12-11 00:00", "Sun 2026-12-13 00:00"]


def test_shortcuts():
    assert local(cron.upcoming("@daily", AMS, 1, after(2026, 11, 29, 12))) == ["Mon 2026-11-30 00:00"]
    assert local(cron.upcoming("@hourly", "UTC", 1, after(2026, 11, 29, 12, 30)), "UTC") == ["Sun 2026-11-29 13:00"]
    assert local(cron.upcoming("@monthly", "UTC", 1, after(2026, 11, 29)), "UTC") == ["Tue 2026-12-01 00:00"]


def test_every_counts_from_its_anchor():
    anchor = after(2026, 11, 29, 10, 0)
    times = cron.upcoming("@every 1h30m", "UTC", 3, after(2026, 11, 29, 12, 0), anchor=anchor)
    assert local(times, "UTC") == ["Sun 2026-11-29 13:00", "Sun 2026-11-29 14:30", "Sun 2026-11-29 16:00"]


def test_once():
    assert local(cron.upcoming("@once 2026-12-24 18:00", AMS, 3, after(2026, 11, 29))) == ["Thu 2026-12-24 18:00"]
    assert cron.upcoming("@once 2026-01-01 08:00", AMS, 3, after(2026, 11, 29)) == []


def test_daylight_saving():
    # spring forward (02:00 -> 03:00): the 02:30 run happens right after the gap
    spring = cron.upcoming("30 2 * * *", AMS, 3, after(2027, 3, 26, 12))
    assert [t.astimezone(cron.zone(AMS)).isoformat() for t in spring] == [
        "2027-03-27T02:30:00+01:00", "2027-03-28T03:30:00+02:00", "2027-03-29T02:30:00+02:00"]
    # fall back (03:00 -> 02:00): the repeated 02:30 runs once
    fall = cron.upcoming("30 2 * * *", AMS, 3, after(2026, 10, 23, 12))
    assert [t.astimezone(cron.zone(AMS)).isoformat() for t in fall] == [
        "2026-10-24T02:30:00+02:00", "2026-10-25T02:30:00+02:00", "2026-10-26T02:30:00+01:00"]


@pytest.mark.parametrize("text, message", [
    ("* * *", "5 fields"),
    ("61 * * * *", "minute must be between 0 and 59"),
    ("5-1 * * * *", "goes backwards"),
    ("*/0 * * * *", "positive number"),
    ("0 0 31 2 *", "never matches"),
    ("@every 10s", "shortest interval"),
    ("@every soon", "needs a duration"),
    ("@once tomorrow", "needs a local date and time"),
    ("@weekly2", "unknown shortcut"),
    ("", "empty"),
])
def test_errors(text, message):
    with pytest.raises(cron.TriggerError, match=message):
        cron.upcoming(text, "UTC", 1)


def test_unknown_time_zone():
    with pytest.raises(cron.TriggerError, match="unknown time zone"):
        cron.upcoming("@daily", "Mars/Olympus", 1)


@pytest.mark.parametrize("text, summary", [
    ("*/15 9-17 * * mon-fri", "Every 15 minutes, between 09:00 and 17:59, Monday to Friday"),
    ("0 9 * * 1-5", "At 09:00, Monday to Friday"),
    ("0 8,12,18 * * *", "At 08:00, 12:00 and 18:00"),
    ("0 12 * * sat,sun", "At 12:00, on weekends"),
    ("5 * * * *", "Every hour, at 5 minutes past"),
    ("0 0 1,15 * *", "At 00:00, on day 1 and 15 of the month"),
    ("@every 1h30m", "Every 1 hour 30 minutes"),
    ("@once 2026-12-24 18:00", "Once, on Thu 24 Dec 2026 at 18:00"),
    ("* * * * *", "Every minute"),
])
def test_describe(text, summary):
    assert cron.describe(text) == summary
