"""Timestamp validation shared by recommendation and monitor quotes."""

from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
MAX_LIVE_AGE = 180


def quote_stamp(quote):
    try:
        minute, second = quote["quote_time"], quote.get("quote_second") or "00"
        if len(minute) != 4 or len(second) != 2 or not (minute + second).isdigit():
            return None
        return datetime.strptime(
            f"{quote['quote_day']} {minute}{second}",
            "%Y-%m-%d %H%M%S",
        ).replace(tzinfo=CST)
    except (KeyError, ValueError, TypeError):
        return None


def is_current(quote, now):
    stamp = quote_stamp(quote)
    return stamp is not None and stamp.date() == now.astimezone(CST).date() and (
        0 <= (now - stamp).total_seconds() <= MAX_LIVE_AGE
    )
