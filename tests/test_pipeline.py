"""End-to-end: moneyman output -> store -> agent -> guarded messages. Synthetic data only."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from calm_budget.agent import Agent
from calm_budget.store import load, merge_run


def row(date, desc, amount, company="max", status="completed", uid=None, account="1234", scraped="2026-12-06T07:05:00.000Z"):
    return {
        "type": "normal", "identifier": None, "date": f"{date}T00:00:00.000Z",
        "processedDate": f"{date}T00:00:00.000Z", "originalAmount": amount,
        "originalCurrency": "ILS", "chargedAmount": amount, "description": desc,
        "memo": "", "status": status, "companyId": company, "account": account,
        "uniqueId": uid or f"{date}_{company}_{account}_{amount}_{desc}_", "hash": "h",
        "scrapedAt": scraped,
    }


# ---------- store ----------

def test_overlapping_runs_do_not_duplicate():
    r1 = [row("2026-12-02", "שופרסל", -100)]
    recs, added = merge_run([], r1)
    recs, added2 = merge_run(recs, r1 + [row("2026-12-03", "רמי לוי", -50)])
    assert added == 1 and added2 == 1 and len(recs) == 2


def test_identical_purchases_same_day_are_kept_apart():
    twice = [row("2026-12-02", "קפה", -12), row("2026-12-02", "קפה", -12)]
    recs, _ = merge_run([], twice)
    recs, _ = merge_run(recs, twice)  # next run sees the same two again
    assert len(recs) == 2


def test_pending_is_replaced_by_the_next_run():
    recs, _ = merge_run([], [row("2026-12-05", "שופרסל", -80, status="pending", uid="p1")])
    recs, _ = merge_run(recs, [row("2026-12-05", "שופרסל", -80, uid="c1")])
    assert [r["status"] for r in recs] == ["completed"]


def test_hash_in_a_bank_id_cannot_collide_with_our_copies():
    recs, _ = merge_run([], [row("2026-12-02", "קפה", -12, uid="a"), row("2026-12-02", "קפה", -12, uid="a")])
    recs, added = merge_run(recs, [row("2026-12-02", "תה", -9, uid="a#2")])  # a different purchase
    assert added == 1 and len(recs) == 3 and "a_2" in {r["uid"] for r in recs}


def test_a_malformed_row_is_skipped_not_fatal():
    bad = [{"date": "yesterday"}, {"chargedAmount": "x"}, "text", None, row("2026-12-02", "שופרסל", -10)]
    recs, added = merge_run([], bad)
    assert added == 1 and recs[0]["description"] == "שופרסל"


def test_pending_of_an_account_not_scraped_this_run_is_kept():
    recs, _ = merge_run([], [row("2026-12-05", "x", -1, status="pending", company="discount")])
    recs, _ = merge_run(recs, [row("2026-12-05", "y", -2, company="max")])
    assert len(recs) == 2


# ---------- agent ----------

@pytest.fixture()
def root(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "budget.json").write_text(json.dumps({
        "plan": {"income": "5,000", "fixed": "3,000", "food_home": "1,240", "savings": "0", "variable": "760"},
        "fund": {"name": "בקרן", "monthly_deposit": "300", "start": "2026-12"},
        "timeline": {"basis": "previous", "days_per_month": "30"},
    }), encoding="utf-8")
    out = tmp_path / "mm"
    out.mkdir()
    (out / "2026-12-06T07_05_00.000Z.json").write_text(json.dumps([
        row("2026-12-03", "שופרסל דיל", -150),
        row("2026-12-04", "מקס איט פיננסים", -999, company="discount"),  # card bill: ignored
        row("2026-12-04", "מכבי שירותי בריאות", -30),
        row("2026-12-01", "משכורת", 5000, company="discount"),
    ], ensure_ascii=False), encoding="utf-8")
    subprocess.run([sys.executable, "-m", "calm_budget", "--root", str(tmp_path), "ingest", str(out)], check=True)
    return tmp_path


def run(root, *args, stdin=None):
    return subprocess.run([sys.executable, "-m", "calm_budget", "--root", str(root), *args],
                          capture_output=True, text=True, input=stdin)


def test_snapshot_end_to_end(root):
    out = run(root, "snapshot", "--today", "2026-12-06").stdout.strip()
    assert out.splitlines()[0] == "אפשר להוציא השבוע על אוכל ובית: 330 ₪"
    assert "עד סוף החודש נשארו לאוכל ובית 1,090 ₪." in out


def test_status_numbers(root):
    st = json.loads(run(root, "status", "--today", "2026-12-06").stdout)
    assert st["food"]["spent_month"] == "150"
    assert st["variable"]["left"] == "760"  # card bill and salary not counted
    assert st["health_fund_spent"] == "30"
    assert st["fund"]["balance"] == "300"
    assert st["data_until"] == "2026-12-06"


def test_unknown_merchant_holds_back_variable_and_asks(root):
    out = root / "mm2"
    out.mkdir()
    (out / "2026-12-07T07_05_00.000Z.json").write_text(json.dumps([row("2026-12-07", "חנות כלשהי", -90)], ensure_ascii=False))
    run(root, "ingest", str(out))
    st = json.loads(run(root, "status", "--today", "2026-12-07").stdout)
    assert st["variable"]["left"] is None
    assert st["question"]["description"] == "חנות כלשהי"
    ref = st["question"]["ref"]
    assert len(ref) == 12 and set(ref) <= set("0123456789abcdef")
    assert run(root, "learn-ref", ref, "variable").stdout.strip() == "נשמר: חנות כלשהי = משתנות"
    st = json.loads(run(root, "status", "--today", "2026-12-07").stdout)
    assert st["variable"]["left"] == "670"


def test_merchant_name_never_becomes_a_command(root):
    # A hostile merchant name, as a bank could deliver it. The agent passes only the
    # reference; nothing in the name is ever run, and the rule stores the name as text.
    name = 'x"; touch pwned; echo "$(touch pwned)`touch pwned`'
    out = root / "mm3"
    out.mkdir()
    (out / "2026-12-07T07_05_00.000Z.json").write_text(json.dumps([row("2026-12-07", name, -90)], ensure_ascii=False))
    run(root, "ingest", str(out))
    st = json.loads(run(root, "status", "--today", "2026-12-07").stdout)
    ref = st["question"]["ref"]
    msg = f"שאלה אחת: {name}, 7/12, 90 ₪. זה אוכל ובית, קבועות או משתנות? החישוב שלי."
    assert run(root, "check", "--today", "2026-12-07", "--quoted-ref", ref, "--allow", "7", "12", stdin=msg).returncode in (0, 1)
    assert run(root, "learn-ref", ref, "variable").returncode == 0
    assert not (root / "pwned").exists() and not (Path.cwd() / "pwned").exists()
    rules = json.loads((root / "state" / "rules.json").read_text(encoding="utf-8"))
    assert rules[0]["pattern"] == name


def test_learn_refuses_bad_input(root):
    assert run(root, "learn-ref", "../../etc", "variable").returncode != 0
    assert run(root, "learn-ref", "0" * 12, "variable").returncode != 0  # no such transaction
    for cat in ("card_bill", "income"):
        assert run(root, "learn", "-", cat, stdin="שופרסל").returncode != 0
    assert run(root, "learn", "-", "variable", stdin="x").returncode != 0  # too short to be a label
    assert run(root, "learn", "-", "variable", "--source", "evil", stdin="שופרסל").returncode != 0
    assert run(root, "learn", "שופרסל", "variable").returncode != 0  # names never on the command line
    ok = run(root, "learn", "-", "food_home", stdin="  סופר\u200b  השכונה\n")
    assert ok.returncode == 0 and ok.stdout.strip() == "נשמר: סופר השכונה = אוכל ובית"


def test_withdraw_then_timeline(root):
    assert run(root, "withdraw", "120", "--item", "א", "--today", "2026-12-10").stdout.strip() == \
        "בקרן יש עכשיו 180 ₪. החישוב שלי."
    out = run(root, "withdraw", "120", "--item", "א", "--today", "2027-01-09").stdout.strip()
    # 300 + 300 - 120 - 120 = 360; 120 over 30 days = 120 a month.
    assert out == "בקרן יש עכשיו 360 ₪. החישוב שלי.\nמחיר חודשי ממוצע: 120 ₪. החישוב שלי."


def test_month_open(root):
    out = run(root, "month-open", "--today", "2027-01-01").stdout.strip()
    assert out.splitlines()[0] == "אפשר להוציא החודש על משתנות: 760 ₪"
    assert "בקרן יש עכשיו 600 ₪." in out


def test_check_free_form_reply(root):
    ok = run(root, "check", "--today", "2026-12-06", stdin="נשארו לאוכל ובית 1,090 ₪. החישוב שלי.")
    assert ok.returncode == 0
    bad = run(root, "check", "--today", "2026-12-06", stdin="נשארו בערך 1,100 ₪. כדאי להתייעץ.")
    assert bad.returncode == 1 and "1100" in bad.stdout and "iron rule" in bad.stdout


def test_freshness_line_when_data_is_old(root):
    out = run(root, "snapshot", "--today", "2026-12-13").stdout
    assert out.strip().endswith("הנתונים עד 6/12.")


def test_records_hold_no_raw_bank_fields(root):
    rec = load(root / "data" / "transactions.json")[0]
    assert set(rec) == {"uid", "date", "description", "amount", "source", "account", "status", "installment", "scraped_at"}


def test_no_bank_data_yet_says_plan_only(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "budget.json").write_text(json.dumps({
        "plan": {"income": "5,000", "fixed": "3,000", "food_home": "1,240", "savings": "0", "variable": "760"},
        "fund": {"name": "בקרן", "monthly_deposit": "300", "start": "2026-12"},
    }), encoding="utf-8")
    out = run(tmp_path, "snapshot", "--today", "2026-12-06").stdout.strip()
    assert out == "התקציב לאוכל ובית לשבוע הזה: 280 ₪\nהשבוע: מ-6/12 עד 12/12, 7 ימים.\nעוד אין נתונים מהבנק, אז זה לפי התוכנית בלבד.\nהחישוב שלי."


# ---------- bank connection and the one-question rule ----------

def test_login_pause_adds_one_calm_line(root):
    (root / "state").mkdir(exist_ok=True)
    (root / "state" / "scrape.json").write_text('{"result": "login", "at": "2026-12-06T04:05+00:00"}')
    out = run(root, "snapshot", "--today", "2026-12-06").stdout.strip()
    assert out.splitlines()[0] == "אפשר להוציא השבוע על אוכל ובית: 330 ₪"
    assert out.endswith("החיבור לבנק מושהה, כדי שהחשבון לא יינעל. אחרי עדכון הסיסמה במאגר הבנק והפעלה אחת, הוא ימשיך.")
    assert json.loads(run(root, "status", "--today", "2026-12-06").stdout)["connection"] == "login"


def test_setup_line_before_any_data(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "state").mkdir()
    (tmp_path / "config" / "budget.json").write_text(json.dumps({
        "plan": {"income": "5,000", "fixed": "3,000", "food_home": "1,240", "savings": "0", "variable": "760"},
        "fund": {"name": "בקרן", "monthly_deposit": "300", "start": "2026-12"},
    }), encoding="utf-8")
    (tmp_path / "state" / "scrape.json").write_text('{"result": "setup"}')
    out = run(tmp_path, "month-open", "--today", "2027-01-01").stdout.strip()
    assert out.endswith("החישוב שלי.\nהחיבור לבנק מחכה לפרטי הכניסה במאגר הבנק.")


def test_ok_or_unknown_results_add_nothing(root):
    (root / "state").mkdir(exist_ok=True)
    for result in ("ok", "error", "vault"):
        (root / "state" / "scrape.json").write_text(json.dumps({"result": result}))
        out = run(root, "snapshot", "--today", "2026-12-06").stdout
        assert "החיבור" not in out


def test_check_allows_one_question_only(root):
    one = run(root, "check", "--today", "2026-12-06", stdin="לאיזה תקציב שייכת הקנייה הזאת?")
    two = run(root, "check", "--today", "2026-12-06", stdin="מה קנית? ואיפה?")
    assert one.returncode == 0
    assert two.returncode == 1 and "question" in two.stdout


def test_app_view_has_status_and_the_weeks_message(root):
    view = json.loads(run(root, "app", "--today", "2026-12-06").stdout)
    assert view["food"]["left_this_week"] == "330"
    assert view["message"].splitlines()[0] == "אפשר להוציא השבוע על אוכל ובית: 330 ₪"
    assert view["fund"]["balance"] == "300"
