"""Save selected finish metrics locally, or list previously saved runs."""

import argparse
import json
from pathlib import Path
import re
import sys
from time import time_ns

from storage import atomic, load_state, read_private, unique_keys, workspace_lock


MAX_RUNS = 50
RUN_COUNTERS = (
    "elapsed_ms", "worker_ms", "closed_assignments", "retries", "accepted_work",
    "corrections", "known_session_assignments", "reused_assignments",
)
TOKEN_COUNTERS = (
    "requests", "total", "input", "output", "cache_read", "cache_write",
    "indexed_assignments", "assignments",
)


def counts(source, keys):
    if not isinstance(source, dict):
        raise ValueError("expected an object with metric counters")
    result = {}
    for key in keys:
        count = source.get(key)
        if type(count) is not int or count < 0:
            raise ValueError(f"invalid metric counter: {key}")
        result[key] = count
    return result


def metrics_only(source):
    if source is None:
        raise ValueError("finish summary has no metrics")
    result = counts(source, RUN_COUNTERS)
    partial = source.get("partial")
    if type(partial) is not bool:
        raise ValueError("invalid partial metrics flag")
    result["partial"] = partial
    for key in ("reuse_rate", "correction_rate"):
        rate = source.get(key)
        if rate is not None and (type(rate) not in (int, float) or not 0 <= rate <= 1):
            raise ValueError(f"invalid metric rate: {key}")
        result[key] = rate
    tokens = source.get("tokens")
    result["tokens"] = None if tokens is None else counts(tokens, TOKEN_COUNTERS)
    return result


def valid_run(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value) is not None


def completed_metrics(receipt):
    summary = receipt.get("summary") if isinstance(receipt, dict) and receipt.get("feature", True) is None else None
    if not isinstance(summary, dict) or summary.get("outcome") != "completed" or not valid_run(summary.get("run")):
        raise ValueError("expected successful state finish output")
    return summary["run"], metrics_only(summary.get("metrics"))


def read_history(path):
    try:
        rows = read_private(path)
    except FileNotFoundError:
        return []
    if not isinstance(rows, list) or len(rows) > MAX_RUNS:
        raise ValueError("invalid run history")
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != {"run", "saved_at_ms", "metrics"}
                or not valid_run(row["run"]) or type(row["saved_at_ms"]) is not int
                or row["saved_at_ms"] < 0 or row["metrics"] != metrics_only(row["metrics"])):
            raise ValueError("invalid run history entry")
    return rows


def history(root, completion):
    with workspace_lock(root):
        local, _ = load_state(root)
        path = local / "history.json"
        rows = read_history(path)
        if completion is None:
            return rows
        # A history file must not create private runtime storage without live state.
        if not (local / "state.json").is_file():
            raise ValueError("save finish output in the workspace that produced it")
        run, metrics = completion
        for row in rows:
            if row["run"] == run:
                return row
        row = dict(run=run, saved_at_ms=time_ns() // 1_000_000, metrics=metrics)
        rows.insert(0, row)
        del rows[MAX_RUNS:]
        atomic(path, rows)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("command", choices=("save", "list"), help="save a finish result from stdin, or list saved runs")
    args = parser.parse_args()
    try:
        completion = completed_metrics(json.load(sys.stdin, object_pairs_hook=unique_keys)) if args.command == "save" else None
        print(json.dumps(history(args.root.resolve(strict=True), completion)))
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
