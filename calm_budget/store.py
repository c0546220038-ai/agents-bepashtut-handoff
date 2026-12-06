"""Transaction store: merges moneyman's output into one deduplicated file.

moneyman (local JSON storage) writes one file per run: a JSON array of rows,
each an israeli-bank-scrapers transaction plus `companyId`, `account`,
`uniqueId`, `hash` and `scrapedAt`. Runs overlap (every run looks back several
days), so the same purchase arrives many times. Merge rules:

- Completed rows are keyed by `uniqueId`. Two genuinely identical purchases on
  the same day share a uniqueId; the store keeps as many copies as the largest
  number seen in any single run, so they are neither merged nor multiplied.
- Pending rows are provisional. Each run replaces all stored pending rows of
  the accounts it covered, so a pending purchase never sits next to its own
  completed version.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from pathlib import Path
from typing import Iterable

from .categorize import Transaction, from_scraper


def _row_to_record(row: dict) -> dict:
    t = from_scraper(row, str(row.get("companyId", "")))
    return {
        # "#" is reserved for the copies merge_run numbers itself.
        "uid": str(row.get("uniqueId") or row.get("hash") or "").replace("#", "_"),
        "date": t.date.isoformat(),
        "description": t.description,
        "amount": t.amount,
        "source": t.source,
        "account": str(row.get("account", "")),
        "status": t.status,
        "installment": list(t.installment) if t.installment else None,
        "scraped_at": str(row.get("scrapedAt", "")),
    }


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    records = sorted(records, key=lambda r: (r["date"], r["source"], r["uid"]))
    path.write_text(json.dumps(records, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def merge_run(stored: list[dict], run_rows: Iterable[dict]) -> tuple[list[dict], int]:
    """Merge one moneyman run into the stored records. Returns (records, added)."""
    run = []
    for r in run_rows:
        try:
            run.append(_row_to_record(r))
        except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
            continue  # a malformed row is skipped, never allowed to stop the merge
    covered = {(r["source"], r["account"]) for r in run}
    kept = [
        r for r in stored
        if not (r["status"] == "pending" and (r["source"], r["account"]) in covered)
    ]
    added = 0
    # Pending: take this run's as they are.
    for r in run:
        if r["status"] == "pending":
            kept.append(r)
            added += 1
    # Completed: as many copies per uid as the most seen in one run.
    have = Counter(r["uid"].split("#")[0] for r in kept if r["status"] != "pending")
    want = Counter(r["uid"] for r in run if r["status"] != "pending")
    first_of: dict[str, dict] = {}
    for r in run:
        if r["status"] != "pending":
            first_of.setdefault(r["uid"], r)
    for uid, n in want.items():
        for k in range(have[uid], n):
            rec = dict(first_of[uid])
            rec["uid"] = uid if k == 0 else f"{uid}#{k + 1}"
            kept.append(rec)
            added += 1
    return kept, added


def ingest_dir(store_path: Path, moneyman_dir: Path) -> int:
    """Merge every moneyman output file in a folder, oldest first."""
    records = load(store_path)
    total = 0
    for f in sorted(moneyman_dir.glob("*.json")):
        rows = json.loads(f.read_text(encoding="utf-8") or "[]")
        records, added = merge_run(records, rows)
        total += added
    save(store_path, records)
    return total


def to_transactions(records: Iterable[dict]) -> list[Transaction]:
    return [
        Transaction(
            date=dt.date.fromisoformat(r["date"]),
            description=r["description"],
            amount=int(r["amount"]),
            source=r["source"],
            status=r["status"],
            identifier=r["uid"],
            installment=tuple(r["installment"]) if r.get("installment") else None,
        )
        for r in records
    ]


def latest_scrape(records: Iterable[dict]) -> str | None:
    stamps = [r["scraped_at"] for r in records if r.get("scraped_at")]
    return max(stamps) if stamps else None

