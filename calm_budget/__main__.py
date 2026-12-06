"""Command line the agent runs. Every printed message has already passed the guard.

    python -m calm_budget --root PATH ingest DIR
    python -m calm_budget --root PATH status [--today YYYY-MM-DD]
    python -m calm_budget --root PATH snapshot | month-open [--today ...]
    python -m calm_budget --root PATH withdraw AMOUNT [--item NAME] [--today ...]
    python -m calm_budget --root PATH learn-ref REF CATEGORY [--source discount|max]
    python -m calm_budget --root PATH learn - CATEGORY [--source ...] < pattern.txt
    python -m calm_budget --root PATH check [--allow N ...] [--quoted-ref REF ...] < message.txt
    python -m calm_budget --root PATH app [--today ...]

`app` prints what the app's home screen shows: the status, plus the week's
message exactly as the engine words it.

`check` exits 0 and prints OK when a free-form reply may be sent, or exits 1
and lists what to rewrite. Numbers allowed: those in today's status, plus any
--allow (meant for dates only).

Merchant names never travel on a command line, where a name could become part
of a command. They are named by REF (status.question.ref, or the app's answer),
or read from a file on stdin (`learn -`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from . import store
from .agent import Agent, allowed_from_status
from .guard import Guard


def _today(s: str | None) -> dt.date:
    return dt.date.fromisoformat(s) if s else dt.datetime.now(ZoneInfo("Asia/Jerusalem")).date()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="calm_budget")
    ap.add_argument("--root", type=Path, default=Path("."))
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ingest"); s.add_argument("dir", type=Path)
    for name in ("status", "snapshot", "month-open", "app"):
        s = sub.add_parser(name); s.add_argument("--today")
    s = sub.add_parser("withdraw"); s.add_argument("amount"); s.add_argument("--item", default=""); s.add_argument("--today")
    s = sub.add_parser("learn"); s.add_argument("pattern", choices=["-"]); s.add_argument("category"); s.add_argument("--source")
    s = sub.add_parser("learn-ref"); s.add_argument("ref"); s.add_argument("category"); s.add_argument("--source")
    s = sub.add_parser("check"); s.add_argument("--today"); s.add_argument("--allow", nargs="*", default=[])
    s.add_argument("--quoted-ref", nargs="*", default=[])
    a = ap.parse_args(argv)

    if a.cmd == "ingest":
        added = store.ingest_dir(a.root / "data" / "transactions.json", a.dir)
        print(f"added {added}")
        return 0

    agent = Agent(a.root)
    if a.cmd == "status":
        print(json.dumps(agent.status(_today(a.today)), ensure_ascii=False, indent=1))
    elif a.cmd == "app":
        today = _today(a.today)
        view = agent.status(today)
        view["message"] = agent.sunday_snapshot(today)
        print(json.dumps(view, ensure_ascii=False, indent=1, sort_keys=True))
    elif a.cmd == "snapshot":
        print(agent.sunday_snapshot(_today(a.today)))
    elif a.cmd == "month-open":
        print(agent.month_open(_today(a.today)))
    elif a.cmd == "withdraw":
        print(agent.withdraw(a.amount, _today(a.today), a.item))
    elif a.cmd == "learn":
        print(agent.learn(sys.stdin.read(), a.category, a.source))
    elif a.cmd == "learn-ref":
        print(agent.learn_ref(a.ref, a.category, a.source))
    elif a.cmd == "check":
        text = sys.stdin.read().strip()
        allowed = allowed_from_status(agent.status(_today(a.today))) | {x.replace(",", "") for x in a.allow}
        quoted = [agent.description_of(r) for r in a.quoted_ref]
        problems = Guard().problems(text, allowed, quoted)
        if problems:
            print("\n".join(problems))
            return 1
        print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
