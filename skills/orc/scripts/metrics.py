"""Per-run delivery windows and read-only OMP counters. Never open session logs."""

from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
import time

from acceptance import text
from wave import slug


ROUTES = ("direct", "lead", "unavailable")


def now_ms():
    return time.time_ns() // 1_000_000


def begin(state, *, partial=False):
    if state["feature"] and state["preferences"]["recovery"] and "timing" not in state:
        state["timing"] = dict(since_ms=now_ms(), partial=partial, active={}, closed=[])


def dispatch(state, task):
    timing = state.get("timing")
    if not timing or state["delivery"][task["id"]]["dispatches"] != 1:
        return
    timing["active"][task["id"]] = dict(start=now_ms(), session=task.get("session"))


def close(state, task, outcome, route):
    timing = state.get("timing")
    if not timing:
        return
    key = task["id"]
    span = timing["active"].pop(key, None)
    if span is not None:
        span.update(id=key, end=max(span["start"], now_ms()), outcome=outcome, route=route,
                    correction=bool(task.get("fixes")), dispatches=state["delivery"][key]["dispatches"])
        timing["closed"].append(span)


def validate(state):
    if "timing" not in state:
        return
    timing = state["timing"]
    if (not state["preferences"]["recovery"] or not isinstance(timing, dict)
            or type(timing.get("since_ms")) is not int or type(timing.get("partial")) is not bool
            or not isinstance(timing.get("closed"), list) or not isinstance(timing.get("active"), dict)
            or not timing["active"].keys() <= state["delivery"].keys()):
        raise ValueError("invalid run timing")
    for span in timing["closed"]:
        if (not isinstance(span, dict) or type(span.get("end")) is not int
                or span.get("outcome") not in ("accepted", "gate", "released")
                or type(span.get("correction")) is not bool or span.get("route") not in (*ROUTES, None)
                or type(span.get("dispatches")) is not int or not 1 <= span["dispatches"] <= 2):
            raise ValueError("invalid completed assignment timing")
        slug(span.get("id"))
    for group in (timing["active"].values(), timing["closed"]):
        for span in group:
            if (not isinstance(span, dict) or type(span.get("start")) is not int or "session" not in span
                    or (span["session"] is not None and not text(span["session"], 200))
                    or type(span.get("end", 0)) is not int
                    or not 0 <= span["start"] <= span.get("end", 2**63 - 1) < 2**63):
                raise ValueError("invalid assignment window")


def token_usage(spans, database):
    """Only count indexed messages in dispatched worker windows, never folder totals."""
    totals = Counter()
    covered = 0
    if not spans:
        return None
    try:
        if database.is_symlink() or not database.is_file():
            return None
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
            for span in spans:
                session = span["session"]
                if not session or not session.endswith(".jsonl") or not Path(session).is_absolute():
                    continue
                row = db.execute("""
                    SELECT count(*), sum(total_tokens), sum(input_tokens), sum(output_tokens),
                           sum(cache_read_tokens), sum(cache_write_tokens)
                    FROM messages WHERE session_file=? AND timestamp>=? AND timestamp<?
                """, (session, span["start"], span["end"])).fetchone()
                if row[0] and all(type(n) is int and n >= 0 for n in row):
                    covered += 1
                    totals.update(dict(zip(("requests", "total", "input", "output", "cache_read", "cache_write"), row)))
    except (OSError, sqlite3.Error):
        # Index absent, locked or incompatible: measurement must never decide acceptance.
        return None
    return dict(totals, indexed_assignments=covered, assignments=len(spans)) if covered else None


def summary(state):
    timing = state.get("timing")
    if not timing:
        return None
    spans = timing["closed"]
    sessions = [s["session"] for s in spans if s["session"]]
    reused = len(sessions) - len(set(sessions))
    accepted = sum(s["outcome"] == "accepted" for s in spans)
    corrections = sum(s["outcome"] == "accepted" and s["correction"] for s in spans)
    return dict(
        partial=timing["partial"], elapsed_ms=max(0, now_ms() - timing["since_ms"]),
        closed_assignments=len(spans), worker_ms=sum(s["end"] - s["start"] for s in spans),
        retries=sum(s["dispatches"] - 1 for s in spans),
        routes=dict(Counter(s["route"] for s in spans if s.get("route"))),
        known_session_assignments=len(sessions), reused_assignments=reused,
        reuse_rate=reused / len(sessions) if sessions else None,
        accepted_work=accepted, corrections=corrections,
        correction_rate=corrections / accepted if accepted else None,
        tokens=token_usage(spans, Path.home() / ".omp/stats.db"),
    )
