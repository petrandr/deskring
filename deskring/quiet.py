"""When Do not disturb is on: for a while, until turned off, or every day at set times."""
from datetime import datetime, time, timedelta

FOREVER = "on"
MORNING = 8


def _window(config, now):
    """The end of the daily quiet time that now is in, or None."""
    if not config["quiet-daily"]:
        return None
    start, end = (time.fromisoformat(config[k]) for k in ("quiet-from", "quiet-to"))
    for day in (now.date() - timedelta(days=1), now.date()):  # it may have begun yesterday
        begins, ends = datetime.combine(day, start), datetime.combine(day, end)
        if start >= end:
            ends += timedelta(days=1)
        if start != end and begins <= now < ends:
            return ends
    return None


def quiet_until(config, now):
    """"" if it is off, FOREVER, or the time when it ends, as ISO text."""
    if config["quiet"] == FOREVER:
        return FOREVER
    ends = [config["quiet"]] if config["quiet"] > now.isoformat() else []
    daily = _window(config, now)
    if daily and daily.isoformat() != config["quiet-skipped"]:
        ends.append(daily.isoformat())
    return max(ends, default="")


def turned(config, choice, now):
    """The settings after a choice: "off", FOREVER, "morning" or a number of minutes."""
    if choice == "off":
        daily = _window(config, now)  # off for the rest of it, not for tomorrow's
        return {"quiet": "", "quiet-skipped": daily.isoformat() if daily else ""}
    if choice == "morning":
        ends = now.replace(hour=MORNING, minute=0, second=0, microsecond=0)
        choice = (ends if ends > now else ends + timedelta(days=1)).isoformat()
    elif choice != FOREVER:
        choice = (now + timedelta(minutes=int(choice))).isoformat(timespec="seconds")
    return {"quiet": choice}
