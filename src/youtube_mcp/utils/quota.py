"""Client-side YouTube API quota tracking.

Since June 2026 the YouTube Data API v3 charges calls to separate quota buckets:

- ``videos.insert`` (upload): own bucket, 1 unit per call, default 100 per day.
- ``search.list``: own bucket, 1 unit per call, default 100 per day.
- every other method: the main bucket, default 10,000 units per day.

This module tracks each bucket and hard-fails when one is exhausted. Daily quotas
reset at midnight Pacific Time, so the tracker's day is the Pacific date.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")

DEFAULT = "default"
VIDEO_INSERT = "video_insert"
SEARCH_LIST = "search_list"

DEFAULT_LIMITS = {
    DEFAULT: 10_000,
    VIDEO_INSERT: 100,
    SEARCH_LIST: 100,
}


class QuotaExhaustedError(Exception):
    def __init__(self, used: int, limit: int, bucket: str = DEFAULT):
        self.used = used
        self.limit = limit
        self.bucket = bucket
        super().__init__(
            f"YouTube API quota exhausted ({bucket}): {used}/{limit} units used today. "
            f"Resets at midnight Pacific Time."
        )


# Operation -> (bucket, cost per call), from Google's Quota Calculator
QUOTA_COSTS = {
    "list": (DEFAULT, 1),
    "insert": (DEFAULT, 50),
    "update": (DEFAULT, 50),
    "delete": (DEFAULT, 50),
    "search": (SEARCH_LIST, 1),
    "video_insert": (VIDEO_INSERT, 1),
    "caption_insert": (DEFAULT, 400),
    "caption_update": (DEFAULT, 450),
    "thumbnail_set": (DEFAULT, 50),
}


def _quota_day() -> date:
    return datetime.now(PACIFIC).date()


class QuotaTracker:
    def __init__(
        self,
        daily_limit: int = DEFAULT_LIMITS[DEFAULT],
        upload_limit: int = DEFAULT_LIMITS[VIDEO_INSERT],
        search_limit: int = DEFAULT_LIMITS[SEARCH_LIST],
    ):
        self.limits = {DEFAULT: daily_limit, VIDEO_INSERT: upload_limit, SEARCH_LIST: search_limit}
        self._used = {bucket: 0 for bucket in self.limits}
        self._date = _quota_day()

    @property
    def daily_limit(self) -> int:
        return self.limits[DEFAULT]

    def _reset_if_new_day(self):
        today = _quota_day()
        if today != self._date:
            self._used = {bucket: 0 for bucket in self.limits}
            self._date = today

    def consume(self, operation: str, count: int = 1):
        """Consume quota for an operation. Raises QuotaExhaustedError if its bucket is exhausted."""
        self._reset_if_new_day()
        bucket, unit = QUOTA_COSTS.get(operation, (DEFAULT, 1))
        cost = unit * count
        if self._used[bucket] + cost > self.limits[bucket]:
            raise QuotaExhaustedError(self._used[bucket], self.limits[bucket], bucket)
        self._used[bucket] += cost

    def used_in(self, bucket: str) -> int:
        self._reset_if_new_day()
        return self._used[bucket]

    def remaining_in(self, bucket: str) -> int:
        self._reset_if_new_day()
        return self.limits[bucket] - self._used[bucket]

    @property
    def used(self) -> int:
        """Units used today in the main bucket."""
        return self.used_in(DEFAULT)

    @property
    def remaining(self) -> int:
        """Units left today in the main bucket."""
        return self.remaining_in(DEFAULT)

    def _bucket_status(self, bucket: str) -> dict:
        return {
            "used": self._used[bucket],
            "remaining": self.limits[bucket] - self._used[bucket],
            "limit": self.limits[bucket],
        }

    def status(self) -> dict:
        self._reset_if_new_day()
        return {
            **self._bucket_status(DEFAULT),
            "uploads": self._bucket_status(VIDEO_INSERT),
            "searches": self._bucket_status(SEARCH_LIST),
            "date": str(self._date),
            "note": "Counted by this server since it started; resets at midnight Pacific Time.",
        }
