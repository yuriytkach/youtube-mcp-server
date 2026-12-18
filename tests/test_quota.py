"""Tests for quota tracking."""

from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest

from youtube_mcp.utils import quota as quota_module
from youtube_mcp.utils.quota import (
    SEARCH_LIST,
    VIDEO_INSERT,
    QuotaExhaustedError,
    QuotaTracker,
    _quota_day,
)


def test_initial_state():
    tracker = QuotaTracker(daily_limit=10_000)
    assert tracker.used == 0
    assert tracker.remaining == 10_000
    assert tracker.used_in(VIDEO_INSERT) == 0
    assert tracker.remaining_in(VIDEO_INSERT) == 100
    assert tracker.remaining_in(SEARCH_LIST) == 100


def test_consume_list():
    tracker = QuotaTracker()
    tracker.consume("list")
    assert tracker.used == 1


def test_search_uses_its_own_bucket():
    tracker = QuotaTracker()
    tracker.consume("search")
    assert tracker.used == 0
    assert tracker.used_in(SEARCH_LIST) == 1


def test_upload_uses_its_own_bucket():
    tracker = QuotaTracker()
    tracker.consume("video_insert")
    assert tracker.used == 0
    assert tracker.used_in(VIDEO_INSERT) == 1


def test_consume_multiple():
    tracker = QuotaTracker()
    tracker.consume("list")
    tracker.consume("search")
    tracker.consume("list", count=3)
    tracker.consume("caption_insert")
    assert tracker.used == 404  # 1 + 3 + 400
    assert tracker.used_in(SEARCH_LIST) == 1


def test_a_full_short_upload_fits_many_times_a_day():
    # upload + update + caption + thumbnail, as done for each Short
    tracker = QuotaTracker()
    for _ in range(20):
        tracker.consume("video_insert")
        tracker.consume("update")
        tracker.consume("caption_insert")
        tracker.consume("thumbnail_set")
    assert tracker.used_in(VIDEO_INSERT) == 20
    assert tracker.used == 20 * 500


def test_exhaust_quota():
    tracker = QuotaTracker(daily_limit=50)
    tracker.consume("list", count=50)
    with pytest.raises(QuotaExhaustedError) as exc_info:
        tracker.consume("list")
    assert exc_info.value.used == 50
    assert exc_info.value.limit == 50
    assert exc_info.value.bucket == "default"


def test_exhaust_upload_bucket_leaves_main_bucket_alone():
    tracker = QuotaTracker(upload_limit=2)
    tracker.consume("video_insert")
    tracker.consume("video_insert")
    with pytest.raises(QuotaExhaustedError) as exc_info:
        tracker.consume("video_insert")
    assert exc_info.value.bucket == VIDEO_INSERT
    tracker.consume("caption_insert")  # main bucket still works
    assert tracker.used == 400


def test_exhaust_search_bucket():
    tracker = QuotaTracker(search_limit=1)
    tracker.consume("search")
    with pytest.raises(QuotaExhaustedError) as exc_info:
        tracker.consume("search")
    assert exc_info.value.bucket == SEARCH_LIST


def test_status():
    tracker = QuotaTracker(daily_limit=10_000)
    tracker.consume("update")
    tracker.consume("video_insert")
    tracker.consume("search")
    status = tracker.status()
    assert status["used"] == 50
    assert status["remaining"] == 9_950
    assert status["limit"] == 10_000
    assert status["uploads"] == {"used": 1, "remaining": 99, "limit": 100}
    assert status["searches"] == {"used": 1, "remaining": 99, "limit": 100}
    assert status["date"] == str(_quota_day())


def test_resets_on_new_day():
    tracker = QuotaTracker(daily_limit=10_000)
    tracker.consume("update")
    tracker.consume("video_insert")
    assert tracker.used == 50

    with patch("youtube_mcp.utils.quota._quota_day", return_value=date(2099, 1, 1)):
        assert tracker.used == 0
        assert tracker.remaining == 10_000
        assert tracker.used_in(VIDEO_INSERT) == 0


def test_day_is_pacific_time():
    # 07:30 UTC on Jan 2 is still Jan 1 in California, so the quota day has not turned yet
    utc = datetime(2027, 1, 2, 7, 30, tzinfo=timezone.utc)
    with patch.object(quota_module, "datetime") as mock_dt:
        mock_dt.now.side_effect = lambda tz: utc.astimezone(tz)
        assert quota_module._quota_day() == date(2027, 1, 1)


def test_unknown_operation_defaults_to_1():
    tracker = QuotaTracker()
    tracker.consume("some_unknown_op")
    assert tracker.used == 1
