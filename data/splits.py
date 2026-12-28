"""Offline register of known split boundaries for raw US equity bars.

For each confirmed forward or reverse split, add its first New York trading date
on the new share basis and the issuer or exchange notice. Check the effective
trading date separately from the record and distribution dates. This register
is deliberately incomplete and is versioned with the replay source code.
"""

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from data.sessions import utc

KNOWN_SPLITS = {
    "AAPL": {
        date(2020, 8, 31): (
            "https://www.sec.gov/Archives/edgar/data/320193/000032019320000062/aapl-20200627.htm"
        ),
    },
    "AMZN": {
        date(2022, 6, 6): (
            "https://www.sec.gov/Archives/edgar/data/1018724/000101872422000009/amzn-20220309.htm"
        ),
    },
    "NVDA": {
        date(2021, 7, 20): (
            "https://nvidianews.nvidia.com/news/nvidia-announces-four-for-one-stock-"
            "split-pending-stockholder-approval-at-annual-meeting-set-for-june-3"
        ),
        date(2024, 6, 10): (
            "https://investor.nvidia.com/news/press-release-details/2024/"
            "NVIDIA-Announces-Financial-Results-for-First-Quarter-Fiscal-2025/"
        ),
    },
    "TSLA": {
        date(2020, 8, 31): (
            "https://ir.tesla.com/press-release/tesla-announces-five-one-stock-split"
        ),
        date(2022, 8, 25): (
            "https://ir.tesla.com/press-release/tesla-announces-three-one-stock-split"
        ),
    },
}


class SplitHistoryError(ValueError):
    """Raw prices from different share bases cannot be combined."""


def _market_date(value: date | str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and len(value) == 10:
        return date.fromisoformat(value)
    return utc(value).tz_convert("America/New_York").date()


def split_between(symbol: str, start: date | str, end: date | str) -> date | None:
    dates = KNOWN_SPLITS.get(symbol.strip().upper())
    if not dates:
        return None
    first, last = _market_date(start), _market_date(end)
    return min((day for day in dates if first < day <= last), default=None)


def reject_split_window(symbol: str, start: date | str, end: date | str) -> None:
    split = split_between(symbol, start, end)
    if split:
        raise SplitHistoryError(
            f"{symbol} raw prices cross a known stock split on {split}. "
            "Use a window including warmup entirely on one side of the split."
        )


def position_split(symbol: str, position: Mapping[str, Any] | None, at: date | str) -> date | None:
    if not position:
        return None
    # Legacy mappings can establish that a position existed without proving its fill time.
    since = position.get("entry_at") or position.get("created_at")
    return split_between(symbol, since, at) if since else None
