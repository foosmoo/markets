from __future__ import annotations

from datetime import datetime, timezone

from clients.slack_bot.formatting import escape_mrkdwn, format_age


def test_escape_mrkdwn() -> None:
    assert escape_mrkdwn("a & b < c > d") == "a &amp; b &lt; c &gt; d"
    assert escape_mrkdwn("<!channel> <@U1>") == "&lt;!channel&gt; &lt;@U1&gt;"


def test_format_age() -> None:
    now = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
    assert format_age(now, datetime(2026, 12, 18, 10, 29, tzinfo=timezone.utc)) == "1m"
    assert format_age(now, datetime(2026, 12, 18, 10, 25, tzinfo=timezone.utc)) == "5m"
    assert (
        format_age(now, datetime(2026, 12, 18, 10, 29, 59, tzinfo=timezone.utc))
        == "<1m"
    )
    assert format_age(now, datetime(2026, 12, 18, 8, 30, tzinfo=timezone.utc)) == "2h"
    assert format_age(now, datetime(2026, 12, 16, 10, 30, tzinfo=timezone.utc)) == "2d"
    assert format_age(now, datetime(2026, 12, 18, 10, 40, tzinfo=timezone.utc)) == "0m"
