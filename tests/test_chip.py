"""Tests with made-up companies and prices. Run: python -m unittest discover tests"""

import contextlib
import io
import json
import logging
import os
import re
import sys
import tempfile
import types
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chip


def row(concept, year, filed, value, latest=None, qa="clean", ticker="TST"):
    return {"ticker": ticker, "concept": concept, "fiscal_year": year, "first_filed": filed,
            "original_value": value, "latest_value": value if latest is None else latest,
            "restated": latest is not None, "qa_status": qa}


def report(year, filed, sales, profit=5e9, cash=6e9, **more):
    return [row("Revenue", year, filed, sales, **more), row("NetIncome", year, filed, profit),
            row("OperatingCashFlow", year, filed, cash)]


GOOD = report(2024, "2025-02-01", 100e9) + report(2025, "2026-02-01", 110e9)
# A growing company with a report every year, so a year of trading always has one to read.
EVERY_YEAR = report(2023, "2024-02-01", 90e9) + GOOD + report(2026, "2027-02-01", 120e9)


def quiet(f, *a, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = f(*a, **k)
    return result, out.getvalue()


def made_up_prices(n=400, start="2025-01-01", seed=7):
    import random
    rng, price, d, out = random.Random(seed), 100.0, date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            o = price * (1 + rng.uniform(-.01, .01))
            price = o * (1 + rng.uniform(-.03, .031))
            out.append((d.isoformat(), o, price))
        d += timedelta(days=1)
    return out


class Checks(unittest.TestCase):
    def ok(self, rows, today="2026-06-01", **k):
        return chip.check_company(rows, "TST", today, **k)

    def test_all_yes(self):
        self.assertTrue(self.ok(GOOD)[0])

    def test_each_no_blocks(self):
        old = report(2024, "2025-02-01", 100e9)
        for bad in (report(2025, "2026-02-01", 90e9), report(2025, "2026-02-01", 110e9, profit=-1),
                    report(2025, "2026-02-01", 110e9, cash=0)):
            ok, _, why = self.ok(old + bad)
            self.assertFalse(ok)
            self.assertIn("No", why)

    def test_report_is_unknown_on_its_filing_day(self):
        rows = GOOD + report(2026, "2027-02-01", 1e9)
        self.assertIn("2025", self.ok(rows, "2027-02-01")[1][0])
        self.assertIn("2026", self.ok(rows, "2027-02-02")[1][0])

    def test_missing_flagged_or_gap_year_skips(self):
        no_cash = [r for r in GOOD if not (r["concept"] == "OperatingCashFlow" and r["fiscal_year"] == 2025)]
        flagged = report(2024, "2025-02-01", 100e9) + [dict(r, qa_status="FLAG:x") for r in report(2025, "2026-02-01", 110e9)]
        gap = report(2023, "2024-02-01", 90e9) + report(2025, "2026-02-01", 110e9)
        blank = report(2024, "2025-02-01", 100e9) + report(2025, "2026-02-01", None)
        nan = report(2024, "2025-02-01", 100e9) + report(2025, "2026-02-01", float("nan"))
        for rows in (no_cash, flagged, gap, blank, nan):
            self.assertEqual(self.ok(rows)[2], "missing number")
        self.assertEqual(self.ok([])[2], "no report")

    def test_old_report_skips(self):
        self.assertEqual(self.ok(GOOD, "2027-03-01")[2], "report too old")

    def test_changed_sales_need_a_person_only_when_live(self):
        rows = report(2024, "2025-02-01", 100e9, latest=80e9) + report(2025, "2026-02-01", 110e9)
        self.assertTrue(self.ok(rows)[0])
        self.assertFalse(self.ok(rows, live=True)[0])


class Trading(unittest.TestCase):
    def run_chip(self, prices, rows=None, **k):
        c = chip.Chip(["TST"], {"TST": prices}, EVERY_YEAR if rows is None else rows, **k)
        return c, quiet(c.live_through, "2025-06-01", "2099-01-01")[1]

    def test_never_uses_tomorrow(self):
        prices = made_up_prices()
        full = self.run_chip(prices)[1]
        cut = self.run_chip(prices[:300])[1]
        self.assertTrue(cut and full.startswith(cut))

    def test_money_adds_up(self):
        sells = 0
        for seed in range(12):                   # a dozen different made-up markets
            prices = made_up_prices(seed=seed)
            c, text = self.run_chip(prices)
            sells += c.sells
            self.assertGreaterEqual(c.cash, 0)
            self.assertEqual(c.buys - c.sells, len(c.shares))
            held = sum(n * prices[-1][2] for n in c.shares.values())
            self.assertAlmostEqual(c.worth("2099-01-01"), c.cash + held, places=6)
            # The wins and losses he prints add up to the change in his wallet.
            printed = sum(int(x.replace(",", "")) * (1 if won == "made" else -1)
                          for won, x in re.findall(r"(made|lost) \$([\d,]+)", text))
            self.assertAlmostEqual(printed, c.cash + sum(c.paid.values()) - chip.START_CASH, delta=c.sells + 1)
        self.assertGreater(sells, 12)

    def test_failed_company_is_never_bought(self):
        c, _ = self.run_chip(made_up_prices(), report(2024, "2024-02-01", 9e9) + report(2025, "2025-02-01", 8e9))
        self.assertEqual(c.buys, 0)
        self.assertGreater(len(c.skips), 0)

    def test_strange_jump_pauses(self):
        prices = made_up_prices()
        prices = prices[:300] + [(d, o / 2, p / 2) for d, o, p in prices[300:]]
        c, text = self.run_chip(prices)
        self.assertIn("split or a spin-off", text)
        self.assertEqual(c.paused["TST"], prices[299][2])


class Today(unittest.TestCase):
    """Running him every day must end up the same as one long run."""

    def test_day_by_day_matches_one_run(self):
        trades = sum(self.compare(made_up_prices(n=320, seed=seed)) for seed in range(6))
        self.assertGreater(trades, 6)

    def compare(self, prices):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(f"{folder}/p")
            Path(f"{folder}/p/WMT.csv").write_text("date,open,close\n" + "".join(f"{d},{o},{c}\n" for d, o, c in prices))
            rows = [dict(r, ticker="WMT") for r in EVERY_YEAR]
            here = os.getcwd()
            os.chdir(folder)
            try:
                with mock.patch.object(chip, "company_rows", lambda *a: (rows, "2099-01-01")), \
                     mock.patch.object(chip, "days_between", lambda a, b: 0 if a == "2099-01-01" else (date.fromisoformat(b) - date.fromisoformat(a)).days):
                    for d, _, _ in prices[200:]:
                        with mock.patch.object(chip, "last_finished_day", lambda d=d: d):
                            quiet(chip.practice_today, ["WMT"], "p")
                saved = json.loads(chip.WALLET.read_text())
            finally:
                os.chdir(here)
        c = chip.Chip(["WMT"], {"WMT": prices}, rows, live=True)
        quiet(c.live_through, prices[200][0], prices[-1][0])
        self.assertAlmostEqual(saved["cash"], c.cash, places=4)
        self.assertEqual(saved["orders"], c.orders)
        self.assertEqual(sorted(saved["shares"]), sorted(c.shares))
        return c.buys + c.sells


    def test_waits_until_every_company_has_the_day(self):
        prices = made_up_prices(n=300)
        with tempfile.TemporaryDirectory() as folder:
            here = os.getcwd()
            os.chdir(folder)
            try:
                with mock.patch.object(chip, "company_rows", lambda *a: ([], None)), \
                     mock.patch.object(chip, "last_finished_day", lambda: prices[-1][0]), \
                     mock.patch.object(chip, "load_prices", lambda *a: {"AAPL": prices, "WMT": prices[:-1]}):
                    quiet(chip.practice_today, ["AAPL", "WMT"], None)
                self.assertEqual(json.loads(chip.WALLET.read_text())["last_day"], prices[-2][0])
            finally:
                os.chdir(here)


class Outside(unittest.TestCase):
    def test_key_answers_become_the_same_rows(self):
        """A stand-in for the API that follows the public docs. It isn't the real one."""
        asked = []

        class Fake:
            def __init__(self, **k): pass

            def fundamentals(self, ticker, as_of):
                asked.append(as_of)
                known = [r for r in GOOD if r["first_filed"] <= as_of]
                newest = max((r["fiscal_year"] for r in known), default=None)
                return {"data_through": "2026-05-30", "fundamentals": [
                    {"concept": r["concept"], "fiscal_year": r["fiscal_year"], "filed": r["first_filed"],
                     "value": r["original_value"], "latest_value": r["latest_value"], "restated": False,
                     "qa_status": "clean"} for r in known if r["fiscal_year"] == newest]}

        with tempfile.TemporaryDirectory() as folder, \
             mock.patch.dict(os.environ, {"TRADEVODATA_API_KEY": "not-a-real-key"}), \
             mock.patch.object(chip.tv, "Client", Fake), mock.patch.object(chip, "CACHE", Path(folder) / "c"):
            rows, loaded = chip.company_rows(["TST"], "2026-06-01", 3)
            chip.company_rows(["TST"], "2026-06-01", 3)
        self.assertEqual(asked, ["2026-06-01", "2026-01-31", "2025-01-31"])   # second time: saved
        self.assertEqual(loaded, "2026-05-30")
        self.assertTrue(chip.check_company(rows, "TST", "2026-06-01")[0])

    def test_other_company_without_a_key_explains(self):
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("TRADEVODATA_API_KEY", None)
            out = io.StringIO()
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(out):
                chip.company_rows(["KO"], "2026-06-01", 3)
        self.assertIn("I need a Tradevo Data key", out.getvalue())
        self.assertIn("KO needs Pro", out.getvalue())

    def test_free_key_company_points_to_the_free_key(self):
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("TRADEVODATA_API_KEY", None)
            out = io.StringIO()
            with self.assertRaises(SystemExit), contextlib.redirect_stdout(out):
                chip.company_rows(["AAPL", "MSFT"], "2026-06-01", 3)
        self.assertIn("No card", out.getvalue())
        self.assertNotIn("Pro", out.getvalue())

    def ask(self, change=None, end="2026-04-24", said=""):
        """Two companies through a stand-in for yfinance. Returns (prices or None, what he said)."""
        import pandas as pd
        days = pd.bdate_range("2026-01-01", periods=80)          # Jan 1 to Apr 22
        columns = pd.MultiIndex.from_product([["AAPL", "WMT"], ["Open", "High", "Low", "Close", "Volume"]])
        table = pd.DataFrame(1.5, index=days, columns=columns)
        if change:
            change(table, days)

        def download(*a, **k):
            self.assertIs(k["threads"], False)                   # all at once broke first runs
            if said:
                logging.getLogger("yfinance").error(said)
            return table

        out, prices = io.StringIO(), None
        with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(download=download)}), \
             contextlib.redirect_stdout(out):
            try:
                prices = chip.load_prices(["AAPL", "WMT"], "2026-01-01", end)
            except SystemExit:
                pass
        return prices, out.getvalue()

    def test_yahoo_table_shape(self):
        def one_blank(table, days):
            table.loc[days[3], ("WMT", "Close")] = float("nan")
        prices, _ = self.ask(one_blank)
        self.assertEqual((len(prices["AAPL"]), len(prices["WMT"])), (80, 79))
        self.assertEqual(prices["AAPL"][0], ("2026-01-01", 1.5, 1.5))

    def test_failed_download_stops_with_a_plain_reason(self):
        def no_wmt(table, days):
            table["WMT"] = float("nan")
        for said, answer in (("YFRateLimitError('Too Many Requests')", "asked too often"),
                             ("OperationalError('database is locked')", "Another program"),
                             ("Could not resolve host", "internet connection"),
                             ("possibly delisted", "spelled right")):
            prices, text = self.ask(no_wmt, said=said)
            self.assertIsNone(prices)
            self.assertIn("no prices from Yahoo Finance for WMT", text)
            self.assertIn(answer, text)

    def test_half_a_download_never_trades(self):
        def stops_early(table, days):
            table.loc[days[60:], "WMT"] = float("nan")
        def hole(table, days):
            table.loc[days[20:30], "WMT"] = float("nan")
        def zero(table, days):
            table.loc[days[70], ("WMT", "Open")] = 0
        def few(table, days):
            table.loc[days[:40], "WMT"] = float("nan")
        for change, answer in ((stops_early, "they stop on"), (hole, "missing in the middle"),
                               (zero, "zero or less"), (few, "only 40 days")):
            prices, text = self.ask(change)
            self.assertIsNone(prices)
            self.assertIn(answer, text)
        prices, text = self.ask(end="2026-06-01")                # both stop weeks too early
        self.assertIsNone(prices)
        self.assertIn("they stop on Apr 22, 2026", text)


if __name__ == "__main__":
    unittest.main()
