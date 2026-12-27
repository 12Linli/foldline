"""Book a calendar event only after Foldline verifies the local time.

A scheduling app (or an AI agent with a calendar tool) must not write
an event for a wall-clock time that never occurs (gap) or occurs
twice (fold) until a human picks what they meant. This example keeps
the three steps separate:

1. check()  -- parse and verify; never writes anything.
2. ask      -- the caller shows candidates and waits for an explicit
               choice ("earlier" / "later" / "cancel", or a new time).
3. book()   -- re-verify with that choice, then write exactly once.

The calendar here is an in-memory list: no network, no real calendar
service, no credentials, and no automatic choice. In particular a
fold verified with fold="both" has status "ok" but two conversions,
so book() refuses to write it -- "ok" is not the same as "one
unambiguous instant to book".

Run it:  python3 examples/calendar_guard.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from foldline import verify_time

CHOICES = ("earlier", "later", "shift", "cancel")


class Calendar:
    """In-memory stand-in for a real calendar write API."""

    def __init__(self):
        self.events = []

    def write(self, event):
        self.events.append(event)
        return event


def check(time_text, zone_name, fold="error", gap="error"):
    """Step 1: verify only. Returns the verify_time() result dict."""
    return verify_time(time_text, zone_name, fold=fold, gap=gap)


def _display_candidates(time_text, zone_name):
    """Both fold candidates, for showing the user -- never for booking.

    fold="both" is a display policy here; the booking path below only
    ever writes a single re-verified instant.
    """
    result = verify_time(time_text, zone_name, to_zone="Asia/Shanghai",
                         fold="both")
    return [{"utc": row["from"]["utc"],
             "offset": row["from"]["offset"],
             "shanghai": row["to"]["local"] + " Asia/Shanghai"}
            for row in result.get("conversions", [])]


def book(calendar, title, time_text, zone_name, choice=None,
         fold="error", gap="error"):
    """Verify, then write at most once. Returns an outcome dict.

    choice is the user's explicit answer after a refusal: "earlier"
    or "later" for a fold, "shift" only if the user explicitly agrees
    to move a gap time forward, or "cancel". Any choice re-runs
    verification from scratch; nothing is carried over from an
    earlier check. Without a unique verified instant, nothing is
    written and the outcome says what to ask next.
    """
    if choice == "cancel":
        return {"status": "cancelled", "written": False}
    if choice is not None and choice not in CHOICES:
        return {"status": "error", "written": False,
                "detail": f"unknown choice {choice!r}; expected one of "
                          + ", ".join(CHOICES)}
    if choice in ("earlier", "later"):
        fold = choice
    elif choice == "shift":
        gap = "shift"

    result = check(time_text, zone_name, fold=fold, gap=gap)

    if result["status"] == "error":
        return {"status": "error", "written": False,
                "detail": result["detail"]}
    if result["status"] == "refused" and result["kind"] == "gap":
        # Zero real candidates: ask for a different time. Never shift
        # silently -- shifting happens only via an explicit choice.
        return {"status": "needs_new_time", "written": False,
                "detail": result["detail"], "candidates": []}
    if result["status"] == "refused":  # fold
        return {"status": "needs_choice", "written": False,
                "detail": result["detail"],
                "candidates": _display_candidates(time_text, zone_name)}
    if len(result["conversions"]) != 1:
        # status "ok" with fold="both": two real instants, still no
        # unique answer, so still no write.
        return {"status": "needs_choice", "written": False,
                "detail": "verified as two instants (fold='both'); "
                          "ask the user to pick earlier or later",
                "candidates": _display_candidates(time_text, zone_name)}

    instant = result["conversions"][0]["from"]
    event = calendar.write({"title": title, "local": instant["local"],
                            "zone": instant["zone"],
                            "offset": instant["offset"],
                            "utc": instant["utc"]})
    return {"status": "booked", "written": True, "event": event}


def main():
    calendar = Calendar()
    scenarios = [
        ("Ordinary time", "Dentist", "2026-06-15 12:00",
         "America/New_York", None),
        ("Gap: never occurs", "Flight", "2026-03-08 02:30",
         "America/New_York", None),
        ("Fold: occurs twice, not yet answered", "Call",
         "2026-11-01 01:30", "America/New_York", None),
        ("Fold: user answered 'later'", "Call", "2026-11-01 01:30",
         "America/New_York", "later"),
        ("Fold: user cancelled", "Call", "2026-11-01 01:30",
         "America/New_York", "cancel"),
    ]
    for label, title, when, zone, choice in scenarios:
        before = len(calendar.events)
        outcome = book(calendar, title, when, zone, choice=choice)
        print(f"{label}: {outcome['status']} "
              f"(writes: {len(calendar.events) - before})")
        for cand in outcome.get("candidates", []):
            print(f"    candidate {cand['utc']} "
                  f"({cand['offset']}, {cand['shanghai']})")
        if outcome["written"]:
            print(f"    booked {outcome['event']['local']} "
                  f"{outcome['event']['offset']} "
                  f"= {outcome['event']['utc']}")
    print(f"calendar holds {len(calendar.events)} event(s)")


if __name__ == "__main__":
    main()
