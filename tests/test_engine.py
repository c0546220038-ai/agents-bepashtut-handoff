"""Engine tests. All numbers here are synthetic examples, not anyone's real budget."""

import datetime as dt
from decimal import Decimal

import pytest

from calm_budget.budget import BudgetPlan, PlanMismatch, variable_left
from calm_budget.categorize import Category, Categorizer, Transaction, from_scraper, one_question, totals
from calm_budget.food import daily_amount, food_status, rounding_adjustment, weekly_plan
from calm_budget.guard import Guard, allowed_numbers
from calm_budget.fund import Fund
from calm_budget.messages import fund_reply, sunday_food_snapshot, timeline_reply
from calm_budget.money import fmt, to_agorot
from calm_budget.timeline import Purchase, monthly_timeline

D = dt.date


# ---------- money ----------

def test_to_agorot_parses_shekel_strings():
    assert to_agorot("1,200") == 120000
    assert to_agorot("2,345.67 ₪") == 234567
    assert to_agorot(Decimal("0.10")) == 10
    assert to_agorot(15) == 1500


def test_to_agorot_rejects_floats_and_extra_decimals():
    with pytest.raises(TypeError):
        to_agorot(1.5)
    with pytest.raises(ValueError):
        to_agorot("1.005")


def test_fmt():
    assert fmt(120000) == "1,200 ₪"
    assert fmt(3290) == "32.90 ₪"
    assert fmt(234567) == "2,345.67 ₪"
    assert fmt(5, symbol=False) == "0.05"


# ---------- food weeks ----------

@pytest.mark.parametrize("year", [2026, 2027, 2028])
@pytest.mark.parametrize("month", range(1, 13))
@pytest.mark.parametrize("monthly", [120000, 99999, 100, 1])
def test_weeks_cover_month_and_sum_exactly(year, month, monthly):
    plan = weekly_plan(monthly, year, month)
    assert sum(w.planned for w in plan) == monthly
    assert plan[0].start == D(year, month, 1)
    for a, b in zip(plan, plan[1:]):
        assert b.start == a.end + dt.timedelta(days=1)
        assert a.end.weekday() == 5  # every week but the last ends on Saturday
    for w in plan[1:]:
        assert w.start.weekday() == 6  # every week but the first starts on Sunday
    assert sum(w.days for w in plan) == (plan[-1].end - plan[0].start).days + 1


def test_december_2026_example():
    # Dec 2026: Tue 1st, 31 days -> weeks of 5,7,7,7,5 days.
    plan = weekly_plan(124000, 2026, 12)
    assert [w.days for w in plan] == [5, 7, 7, 7, 5]
    assert [w.planned for w in plan] == [20000, 28000, 28000, 28000, 20000]
    assert daily_amount(124000, 2026, 12) == 4000


@pytest.mark.parametrize("month", range(1, 13))
def test_week_is_daily_times_days_and_last_week_takes_rounding(month):
    monthly = 100000  # 1,000 ₪: does not divide evenly by 28/30/31
    plan = weekly_plan(monthly, 2027, month)
    daily = daily_amount(monthly, 2027, month)
    for w in plan[:-1]:
        assert w.planned == daily * w.days  # checkable by hand
    last = plan[-1]
    adj = rounding_adjustment(monthly, 2027, month)
    assert last.planned == daily * last.days + adj
    assert abs(adj) < 31  # rounding can never move more than half an agora per day


def test_december_rounding_goes_to_last_week():
    plan = weekly_plan(100000, 2026, 12)  # 1,000 / 31 = 32.26 a day
    assert [w.planned for w in plan] == [16130, 22582, 22582, 22582, 16124]
    assert sum(w.planned for w in plan) == 100000


def test_rollover_leftover_and_overspend():
    monthly = 124000  # 40 a day in Dec 2026
    # Week 1 (1–5/12, plan 200): spent 150 -> 50 rolls into week 2 (plan 280).
    s = food_status(monthly, D(2026, 12, 6), [(D(2026, 12, 3), 15000)])
    assert s.available_this_week == 33000
    assert s.left_month == 109000
    # Spent 260 in week 1 instead -> week 2 has 280 - 60.
    s = food_status(monthly, D(2026, 12, 6), [(D(2026, 12, 3), 26000)])
    assert s.available_this_week == 22000


def test_rollover_does_not_cross_months():
    s = food_status(124000, D(2027, 1, 3), [(D(2026, 12, 30), 50000)])
    assert s.spent_month == 0
    assert s.left_month == 124000


def test_refund_is_negative_spend():
    s = food_status(124000, D(2026, 12, 4), [(D(2026, 12, 2), 10000), (D(2026, 12, 3), -2500)])
    assert s.spent_this_week == 7500


def test_future_dated_spend_not_counted_yet():
    s = food_status(124000, D(2026, 12, 2), [(D(2026, 12, 4), 10000)])
    assert s.spent_this_week == 0 and s.spent_month == 0


# ---------- accumulating fund ----------

def test_fund_accumulates_and_subtracts():
    f = Fund(monthly_deposit=30000, start_year=2026, start_month=12)
    assert f.balance(D(2026, 12, 5)) == 30000
    assert f.withdraw(D(2026, 12, 10), 12000) == 18000
    # Next month: previous balance + new deposit.
    assert f.balance(D(2027, 1, 1)) == 48000
    assert f.balance(D(2026, 11, 30)) == 0  # before the start month


def test_fund_rejects_non_positive_withdrawal():
    f = Fund(30000, 2026, 12)
    with pytest.raises(ValueError):
        f.withdraw(D(2026, 12, 2), 0)


# ---------- timeline price ----------

def test_timeline_longer_gap_means_lower_monthly_price():
    ps = [
        Purchase(D(2027, 1, 1), 30000, "a"),
        Purchase(D(2027, 1, 31), 30000, "a"),  # 30 days
        Purchase(D(2027, 3, 31), 30000, "a"),  # 59 days: lasted longer
    ]
    pts = monthly_timeline(ps, days_per_month=Decimal(30))
    assert [p.days for p in pts] == [30, 59]
    assert pts[0].monthly_average == 30000
    assert pts[1].monthly_average == 15254  # 300 / 59 * 30 = 152.54
    assert pts[1].change_from_previous == -14746


def test_timeline_basis_previous_vs_new():
    ps = [Purchase(D(2027, 1, 1), 20000), Purchase(D(2027, 1, 31), 40000)]
    prev = monthly_timeline(ps, basis="previous", days_per_month=Decimal(30))[0]
    new = monthly_timeline(ps, basis="new", days_per_month=Decimal(30))[0]
    assert prev.monthly_average == 20000
    assert new.monthly_average == 40000


def test_timeline_items_tracked_separately_and_same_day_merged():
    ps = [
        Purchase(D(2027, 1, 1), 10000, "a"),
        Purchase(D(2027, 1, 1), 5000, "a"),
        Purchase(D(2027, 1, 16), 9000, "b"),
        Purchase(D(2027, 1, 31), 9000, "a"),
    ]
    pts = monthly_timeline(ps, days_per_month=Decimal(30))
    assert len(pts) == 1  # item b has a single purchase so far
    assert pts[0].item == "a" and pts[0].monthly_average == 15000


# ---------- budget structure ----------

def test_plan_must_add_up_exactly():
    plan = BudgetPlan.from_lines(500000, 300000, 100000, 0)
    assert plan.variable == 100000
    assert variable_left(plan, 25050) == 74950
    with pytest.raises(PlanMismatch):
        BudgetPlan(500000, 300000, 100000, 0, 100001)


# ---------- categorization ----------

def T(desc, amount, source="max", day=1):
    return Transaction(D(2026, 12, day), desc, amount, source)


def test_max_bill_in_discount_is_never_counted():
    c = Categorizer()
    items = [
        c.categorize(T("שופרסל דיל", 20000)),
        c.categorize(T("מקס איט פיננסים", 20000, source="discount")),
    ]
    assert items[1].category is Category.CARD_BILL
    t = totals(items)
    assert t[Category.FOOD_HOME] == 20000
    assert t[Category.CARD_BILL] == 0


def test_pharmacy_is_not_mistaken_for_supermarket():
    c = Categorizer().categorize(T("סופר-פארם", 4500))
    assert c.category is Category.FOOD_HOME and not c.confident


def test_health_fund_is_separate():
    assert Categorizer().categorize(T("מכבי שירותי בריאות", 3000)).category is Category.HEALTH_FUND


def test_learned_rule_wins_and_is_confident():
    c = Categorizer()
    c.learn("וולט", Category.VARIABLE)
    r = c.categorize(T("וולט מרקט", 8000))
    assert r.category is Category.VARIABLE and r.confident


def test_unknown_is_variable_but_asks_one_question_largest_first():
    c = Categorizer()
    items = [c.categorize(T("חנות א", 1000)), c.categorize(T("חנות ב", 9000))]
    q = one_question(items)
    assert q is not None and q.txn.description == "חנות ב"


def test_discount_credit_is_income():
    assert Categorizer().categorize(T("משכורת", -500000, source="discount")).category is Category.INCOME


def test_from_scraper_sign_and_fields():
    t = from_scraper(
        {"date": "2026-12-03T22:00:00.000Z", "description": " שופרסל ", "chargedAmount": -123.4,
         "status": "completed", "identifier": 77, "installments": {"number": 2, "total": 3}},
        "max",
    )
    assert t.amount == 12340 and t.description == "שופרסל"
    assert t.installment == (2, 3) and t.identifier == "77"


# ---------- guard + templates ----------

def test_guard_blocks_invented_number_and_alarm_words():
    g = Guard()
    ok = "אפשר להוציא השבוע: 280 ₪\nהחישוב שלי."
    assert g.problems(ok, allowed_numbers([28000])) == []
    bad = "שימו לב! חרגת. נשארו בערך 281 ₪"
    issues = g.problems(bad, allowed_numbers([28000]))
    assert any("281" in i for i in issues)
    assert any("בערך" in i for i in issues)
    assert "exclamation mark" in issues
    assert any("החישוב שלי" in i for i in issues)


def test_sunday_snapshot_passes_guard_and_starts_with_the_number():
    s = food_status(124000, D(2026, 12, 6), [(D(2026, 12, 3), 15000)])
    text = sunday_food_snapshot(s, 124000)
    first = text.splitlines()[0]
    assert "330 ₪" in first
    assert "מ-6/12 עד 12/12" in text and text.endswith("החישוב שלי.")


def test_snapshot_when_week_is_already_used_stays_calm():
    s = food_status(124000, D(2026, 12, 6), [(D(2026, 12, 3), 60000)])
    text = sunday_food_snapshot(s, 124000)
    assert text.startswith("עד סוף החודש נשארו לאוכל ובית: 640 ₪")


def test_snapshot_when_month_is_used_up():
    s = food_status(124000, D(2026, 12, 27), [(D(2026, 12, 3), 130000)])
    text = sunday_food_snapshot(s, 124000)
    assert "ב-1/1 מתחיל חודש חדש" in text


def test_fund_and_timeline_replies():
    assert fund_reply(48000) == "בקרן יש עכשיו 480 ₪. החישוב שלי."
    assert fund_reply(48000, "בקרן החיסכון לרכב").startswith("בקרן החיסכון לרכב יש")
    pts = monthly_timeline(
        [Purchase(D(2027, 1, 1), 30000), Purchase(D(2027, 1, 31), 30000), Purchase(D(2027, 3, 31), 30000)],
        days_per_month=Decimal(30),
    )
    assert timeline_reply(pts[1]) == "מחיר חודשי ממוצע: 152.54 ₪. פחות ב-147.46 ₪ מהקודם. החישוב שלי."


def test_timeline_default_month_is_30_days():
    pts = monthly_timeline([Purchase(D(2027, 1, 1), 30000), Purchase(D(2027, 1, 31), 30000)])
    assert pts[0].monthly_average == 30000


# ---------- iron rule: no health opinions ----------

@pytest.mark.parametrize("text", [
    "בקרן יש עכשיו 480 ₪. כדאי להתייעץ עם רופא. החישוב שלי.",
    "בקרן יש עכשיו 480 ₪. שים לב למינון. החישוב שלי.",
    "זה לא בריא. בקרן יש עכשיו 480 ₪. החישוב שלי.",
    "בקרן יש עכשיו 480 ₪. אני מודאג. החישוב שלי.",
    "בקרן יש עכשיו 480 ₪. זה לא טוב. החישוב שלי.",
    "בקרן יש עכשיו 480 ₪. אפשר לפנות לקו חם. החישוב שלי.",
    "בקרן יש עכשיו 480 ₪. Please consult a Doctor. החישוב שלי.",
])
def test_iron_rule_blocks_any_health_opinion(text):
    issues = Guard().problems(text, allowed_numbers([48000]))
    assert any(i.startswith("iron rule") for i in issues)


def test_iron_rule_allows_health_fund_merchant_in_itemised_list():
    text = "פירוט: מכבי שירותי בריאות 30 ₪. החישוב שלי."
    assert Guard().problems(text, allowed_numbers([3000])) == []


def test_all_templates_obey_the_iron_rule():
    g = Guard()
    texts = [fund_reply(48000), fund_reply(48000, "בקרן התרופות")]
    s = food_status(124000, D(2026, 12, 6), [(D(2026, 12, 3), 15000)])
    texts.append(sunday_food_snapshot(s, 124000))
    pts = monthly_timeline([Purchase(D(2027, 1, 1), 30000), Purchase(D(2027, 3, 1), 30000)])
    texts.append(timeline_reply(pts[0]))
    for t in texts:
        assert not [i for i in g.problems(t, set(map(str, range(100000)))) if i.startswith("iron rule")]


def test_quoted_merchant_names_are_data_not_opinions():
    text = "פירוט: מרכז רפואי הדר 30 ₪. החישוב שלי."
    g = Guard()
    assert any(i.startswith("iron rule") for i in g.problems(text, allowed_numbers([3000])))
    assert g.problems(text, allowed_numbers([3000]), quoted=["מרכז רפואי הדר"]) == []
    # The agent's own words are still checked around a quoted name.
    bad = "פירוט: מרכז רפואי הדר 30 ₪. כדאי להתייעץ. החישוב שלי."
    assert g.problems(bad, allowed_numbers([3000]), quoted=["מרכז רפואי הדר"])


def test_empty_or_tiny_quoted_strings_do_not_open_the_guard():
    g = Guard()
    bad = "נשאר לך 30 ₪. כדאי להתייעץ עם רופא. החישוב שלי."
    for q in ([""], [" "], ["ע"], ["", "רופא"][:1]):
        assert any(i.startswith("iron rule") for i in g.problems(bad, allowed_numbers([3000]), quoted=q)), q


def test_invisible_characters_cannot_hide_a_word():
    g = Guard()
    hidden = "נשאר לך 30 ₪. כדאי להת\u200bייעץ. בער\u200dך. החישוב שלי."
    found = g.problems(hidden, allowed_numbers([3000]))
    assert "invisible or non-normal characters" in found
    assert any(i.startswith("iron rule") for i in found) and any("בערך" in i for i in found)
    rlo = "נשאר לך 30 ₪.\u202e החישוב שלי."
    assert "invisible or non-normal characters" in g.problems(rlo, allowed_numbers([3000]))


def test_numbers_inside_names_and_refs_are_not_engine_numbers():
    from calm_budget.agent import allowed_from_status
    st = {"variable": {"left": "670"}, "question": {"ref": "a1b2c3d4e5f6", "description": "סניף 4321", "amount": "90", "date": "2026-12-07"}}
    allowed = allowed_from_status(st)
    assert {"670", "90"} <= allowed
    assert "4321" not in allowed and "1" not in allowed and "2" not in allowed
