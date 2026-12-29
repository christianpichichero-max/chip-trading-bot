"""Chip: a practice trading bot that looks at the company before he buys.

    python chip.py                       replay the last year on five free companies
    python chip.py today                 practice from today on, with a saved wallet
    python chip.py --tickers MSFT,TSLA   other companies (needs a Tradevo Data key)

Fake money only. Chip never connects to a broker and can't place a real order.
This is information, not investment advice.
"""

import argparse
import csv
import io
import json
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import tradevodata as tv

START_CASH = 10_000
FAST, SLOW = 20, 50          # days in the two price averages
OLD_REPORT_DAYS = 380        # a yearly report older than this should have been replaced
OLD_DATA_DAYS = 14           # in "today" mode, how far behind the company data may be
PRICE_GAP_DAYS = 7           # more days than this without a price means some are missing
STRANGE_JUMP = 0.40          # a one-day move this big is usually a split or a spin-off
SAMPLE = ["AAPL", "HON", "NFLX", "NVDA", "WMT"]                     # no key needed
FREE_KEY = SAMPLE + ["AMZN", "GOOGL", "META", "MSFT", "TSLA"]       # the free key covers these
NAMES = {"AAPL": "Apple", "HON": "Honeywell", "NFLX": "Netflix", "NVDA": "NVIDIA",
         "WMT": "Walmart", "AMZN": "Amazon", "GOOGL": "Alphabet", "META": "Meta",
         "MSFT": "Microsoft", "TSLA": "Tesla"}
WALLET = Path("chip_wallet.json")
CACHE = Path("chip_cache")
FREE_KEY_PAGE = "https://tradevodata.com/free-key?utm_source=github&utm_medium=repo&utm_campaign=chip-bot"
PRO_PAGE = "https://tradevodata.com/?utm_source=github&utm_medium=repo&utm_campaign=chip-bot#pricing"


# ------------------------------------------------------------------ the checks
#
# Each check gets two yearly reports: `now` (the newest one Chip could have read
# that day) and `before` (the year before it). It returns yes or no, plus the
# numbers it looked at. To teach Chip a new check, write a function like these
# and add it to CHECKS. If a number is missing, Chip skips the trade by himself.

def sales_grew(now, before):
    """Did it sell more than the year before?"""
    return now["Revenue"] > before["Revenue"], f"{money(before['Revenue'])} -> {money(now['Revenue'])}"


def made_profit(now, before):
    """Did it make a profit?"""
    return now["NetIncome"] > 0, money(now["NetIncome"])


def cash_came_in(now, before):
    """Did the business bring in cash?"""
    return now["OperatingCashFlow"] > 0, money(now["OperatingCashFlow"])


CHECKS = [sales_grew, made_profit, cash_came_in]


# ------------------------------------------------------------ reading a company

class Missing(Exception):
    """A number Chip needs isn't there. He never guesses it."""


class Report(dict):
    """One yearly report: {"Revenue": 713163000000.0, ...}"""

    def __init__(self, year):
        super().__init__()
        self.year, self.filed, self.changed = year, "", {}

    def __missing__(self, name):
        raise Missing(f"my {self.year} report has no clean number for {name}")


def day(value):
    """Any date as YYYY-MM-DD text, so dates can be compared safely."""
    return (value.isoformat() if hasattr(value, "isoformat") else str(value or ""))[:10]


def reports_known_on(rows, ticker, today):
    """The company's yearly reports that were filed BEFORE `today`, by year."""
    reports = {}
    for r in rows:
        filed = day(r["first_filed"])
        if r["ticker"] != ticker or not filed or filed >= today:
            continue
        report = reports.setdefault(int(r["fiscal_year"]), Report(int(r["fiscal_year"])))
        report.filed = max(report.filed, filed)
        value = r["original_value"]          # the number as first reported
        if r["qa_status"] == "clean" and isinstance(value, (int, float)) and value == value:
            report[r["concept"]] = float(value)
            if r["restated"]:
                report.changed[r["concept"]] = r["latest_value"]
    return reports


def check_company(rows, ticker, today, live=False):
    """Run every check. Returns (ok to buy, lines to say, short reason)."""
    reports = reports_known_on(rows, ticker, today)
    if not reports:
        return False, ["I have no yearly report for this one from before today."], "no report"
    now = reports[max(reports)]              # the newest one
    before = reports.get(now.year - 1)
    lines = [f"Newest yearly report I can use: {now.year}, filed {pretty(now.filed)}."]
    if days_between(now.filed, today) > OLD_REPORT_DAYS:
        lines.append("That's too old. There should be a newer one, and I don't have it.")
        return False, lines, "report too old"
    if before is None:
        lines.append("I don't have the year before it, so I can't compare.")
        return False, lines, "missing number"

    answers = []
    for check in CHECKS:
        question = check.__doc__.strip()
        try:
            yes, numbers = check(now, before)
        except Missing as gap:
            lines.append(f"{paint(' ?? ', 'yellow')} {question:<41} {gap}")
            return False, lines, "missing number"
        answers.append(yes)
        lines.append(f"{paint(' YES', 'green') if yes else paint('  NO', 'red')} {question:<41} {numbers}")

    changed = before.changed.get("Revenue")
    if changed and (live or not all(answers)):
        # In a replay, a change could have come later than that day, so it never decides.
        lines.append(f"Careful: the company has since changed its {before.year} sales to {money(changed)}.")
        lines.append("The two years may not cover the same business. A person should look.")
    if not all(answers):
        first_no = CHECKS[answers.index(False)].__doc__.strip()
        return False, lines, f'"{first_no}" No'
    if changed and live:
        return False, lines, "a person should compare the two years"
    return True, lines, ""


# ----------------------------------------------------------- where data comes from

def company_rows(tickers, end, how_many_years):
    """Company numbers: the free sample, or Tradevo Data when there's a key."""
    if not os.environ.get("TRADEVODATA_API_KEY"):
        extra = [t for t in tickers if t not in SAMPLE]
        if extra:
            free = all(t in FREE_KEY for t in extra)
            stop(f"For {', '.join(extra)} I need a Tradevo Data key.\n"
                 f"Without one I know five companies: {', '.join(SAMPLE)}.\n\n"
                 + (f"A free key covers what you asked for. No card: {FREE_KEY_PAGE}\n" if free else
                    f"A free key (no card) covers ten companies: {', '.join(FREE_KEY)}.\n"
                    f"{', '.join(t for t in extra if t not in FREE_KEY)} needs Pro, $29 a month: {PRO_PAGE}\n") +
                 "Save it as TRADEVODATA_API_KEY. The README shows how. Never paste it in a chat.")
        return tv.sample(to_pandas=False), None

    client, rows, loaded = tv.Client(warn_on_flags=False), [], None
    CACHE.mkdir(exist_ok=True)
    for ticker in tickers:
        ask = end
        for _ in range(how_many_years):      # each answer holds one yearly report
            answer = ask_tradevo(client, ticker, ask)
            loaded = min(filter(None, [loaded, answer.get("data_through")]), default=None)
            found = answer.get("fundamentals") or []
            for r in found:
                rows.append({"ticker": ticker, "concept": r["concept"],
                             "fiscal_year": r["fiscal_year"], "first_filed": r["filed"],
                             "original_value": r["value"], "latest_value": r.get("latest_value"),
                             "restated": r.get("restated"), "qa_status": r.get("qa_status")})
            filed = [day(r["filed"]) for r in found if r["concept"] == "Revenue"]
            if not filed:
                break
            ask = add_days(filed[0], -1)     # next time, the day before that report came out
    return rows, day(loaded) if loaded else None


def ask_tradevo(client, ticker, as_of):
    """One question to the API. Answers are kept for the day, to save requests."""
    saved = CACHE / f"{ticker}-{as_of}-{date.today()}.json"
    if saved.exists():
        return json.loads(saved.read_text(encoding="utf-8"))
    try:
        answer = client.fundamentals(ticker, as_of=as_of)
    except tv.NotFoundError:
        stop(f"Tradevo Data doesn't cover {ticker}. It has US companies that still file with the SEC.")
    except tv.TradevoDataError as problem:
        stop(f"Tradevo Data said no when I asked about {ticker}: {problem}")
    saved.write_text(json.dumps(answer), encoding="utf-8")
    return answer


def load_prices(tickers, start, end, folder=None):
    """Daily prices as {ticker: [(day, open, close), ...]}, oldest first."""
    if folder:                               # your own files: TICKER.csv with date,open,close
        prices, said = {}, ""
        for t in tickers:
            path = Path(folder) / f"{t}.csv"
            if not path.exists():
                stop(f"I can't find {path}.")
            with open(path, newline="", encoding="utf-8") as f:
                prices[t] = sorted((r["date"], float(r["open"]), float(r["close"]))
                                   for r in csv.DictReader(f) if start <= r["date"] <= end)
    else:
        prices, said = ask_yahoo(tickers, start, end)
    trust_prices(prices, start, end, said, "my price files" if folder else "Yahoo Finance")
    return prices


def ask_yahoo(tickers, start, end):
    """Download prices with yfinance. Returns them, plus anything yfinance complained about."""
    try:
        import yfinance
    except ImportError:
        stop("I need one more piece. Run: pip install yfinance")
    notes = io.StringIO()                    # keep yfinance's own error text off the screen
    log, catcher = logging.getLogger("yfinance"), logging.StreamHandler(notes)
    others, log.handlers = log.handlers, [catcher]
    passes_on, log.propagate = log.propagate, False
    try:
        # One company at a time. On a first run yfinance creates a small file to remember
        # things in, and several downloads at once can lock each other out of it.
        table = yfinance.download(tickers, start=start, end=add_days(end, 1), auto_adjust=True,
                                  group_by="ticker", progress=False, threads=False)
    except Exception as problem:             # whatever went wrong, there are no prices to use
        table = None
        notes.write(repr(problem))
    finally:
        log.handlers, log.propagate = others, passes_on
    prices = {}
    for t in tickers:
        try:
            rows = table[t][["Open", "Close"]].dropna()
            prices[t] = [(day(when), float(o), float(c)) for when, o, c in rows.itertuples()]
        except (KeyError, TypeError):
            prices[t] = []
    return prices, notes.getvalue()


def trust_prices(prices, start, end, said, source):
    """Stop unless every company has a full set of prices. Half a download gives wrong answers."""
    empty = [t for t in prices if not prices[t]]
    if empty:
        if "RateLimit" in said or "Too Many Requests" in said:
            why = "Yahoo says I asked too often. Wait a few minutes, then run me again."
        elif "locked" in said:
            why = "Another program is using the same price files. Close it, then run me again."
        elif len(empty) == len(prices) > 1 or "resolve" in said or "onnection" in said:
            why = "I couldn't reach Yahoo. Check your internet connection, then run me again."
        else:
            why = "Check the ticker is spelled right, then run me again."
        stop(f"I got no prices from {source} for {', '.join(empty)}, so I stopped before trading.\n{why}"
             + (f"\n\nIf it keeps happening, this is the error: {' '.join(said.split())[:150]}" if said else ""))

    everyone = sorted({d for rows in prices.values() for d, _, _ in rows})
    for t, rows in prices.items():
        days = [d for d, _, _ in rows]
        missed = [d for d in everyone if days[0] <= d <= days[-1]]
        if len(rows) <= SLOW:
            wrong = f"there are only {len(rows)} days of them, and I need more than {SLOW}"
        elif min(min(o, c) for _, o, c in rows) <= 0:
            wrong = "one of them is zero or less"
        elif days_between(days[-1], end) > PRICE_GAP_DAYS:
            wrong = f"they stop on {pretty(days[-1])}"
        elif len(missed) - len(rows) > 3 or any(days_between(a, b) > PRICE_GAP_DAYS for a, b in zip(days, days[1:])):
            wrong = "there are days missing in the middle"
        else:
            if days_between(start, days[0]) > PRICE_GAP_DAYS:
                say(f"My prices for {name(t)} only start on {pretty(days[0])}, so I can't watch it before then.")
            continue
        stop(f"I can't trust the prices from {source} for {t}: {wrong}.\n"
             "So I stopped before trading. Try again later, or leave that one out with --tickers.")


# ------------------------------------------------------------------ Chip himself

class Chip:
    def __init__(self, tickers, prices, rows, live=False, saved=None):
        self.tickers, self.rows, self.live = tickers, rows, live
        self.days = {t: [p[0] for p in prices[t]] for t in tickers}
        self.open = {t: {d: o for d, o, _ in prices[t]} for t in tickers}
        self.close = {t: [p[2] for p in prices[t]] for t in tickers}
        saved = saved or {}
        self.cash = saved.get("cash", float(START_CASH))
        self.shares = saved.get("shares", {})     # ticker -> how many
        self.paid = saved.get("paid", {})         # ticker -> dollars paid
        self.orders = saved.get("orders", {})     # ticker -> "buy" or "sell" at next open
        self.paused = saved.get("paused", {})     # ticker -> last price before a strange jump
        self.skips, self.buys, self.sells = [], 0, 0
        self.passed = {}                          # ticker -> the report that already passed

    def averages(self, t, i):
        closes = self.close[t][: i + 1]
        return sum(closes[-FAST:]) / FAST, sum(closes[-SLOW:]) / SLOW

    def live_through(self, start, end, new=True):
        """Go through the days one at a time. Chip never sees tomorrow.

        On a brand new wallet's first day, a chart that is already up counts as a buy signal."""
        all_days = sorted({d for t in self.tickers for d in self.days[t] if start <= d <= end})
        for today in all_days:
            for t in self.tickers:
                if today in self.open[t]:
                    self.one_day(t, today, first=new and today == all_days[0])

    def one_day(self, t, today, first):
        i = self.days[t].index(today)
        if t in self.paused or i < SLOW:
            return
        jump = self.close[t][i] / self.close[t][i - 1] - 1
        if abs(jump) > STRANGE_JUMP:
            self.paused[t] = self.close[t][i - 1]
            self.orders.pop(t, None)
            heading(today, t)
            say(f"The price moved {jump:+.0%} in one day. That looks like a split or a spin-off, "
                "not a normal day.", "I'm leaving this one alone. A person should look.")
            return
        self.fill_order(t, today)

        fast, slow = self.averages(t, i)
        fast_was, slow_was = self.averages(t, i - 1)
        turned_up = fast > slow and (fast_was <= slow_was or (first and t not in self.shares))
        if turned_up and t not in self.shares:
            heading(today, t)
            say(f"The chart says buy. The {FAST}-day average price is above the {SLOW}-day average.",
                "That's only the price. Let me look at the company.")
            ok, lines, why = check_company(self.rows, t, today, self.live)
            if ok and self.passed.get(t) == lines[0]:
                lines = [lines[0], "Same report as last time, and it passed every check."]
            elif ok:
                self.passed[t] = lines[0]
            say(*lines, pause=0.5)
            if ok and self.cash >= 1:
                self.orders[t] = "buy"
                say(paint(f"{len(CHECKS)} for {len(CHECKS)}. I'll buy at the next open.", "green"))
            elif ok:
                say("The company passes, but I'm out of practice money.")
            else:
                self.skips.append((today, t, why))
                say(paint("So I'm skipping this one.", "yellow"))
        elif fast < slow and t in self.shares:
            self.orders[t] = "sell"               # the company check never makes him sell

    def fill_order(self, t, today):
        order, price = self.orders.pop(t, None), self.open[t][today]
        if order == "buy":
            spend = min(START_CASH / len(self.tickers), self.cash)
            self.cash -= spend
            self.shares[t], self.paid[t] = spend / price, spend
            self.buys += 1
            event(today, f"Bought {dollars(spend)} of {name(t)} at ${price:,.2f} a share.")
        elif order == "sell":
            got = self.shares.pop(t) * price
            self.cash += got
            change = got - self.paid.pop(t)
            self.sells += 1
            event(today, f"Sold {name(t)} at ${price:,.2f}. The chart turned down. That one "
                         + paint(f"{'made' if change >= 0 else 'lost'} {dollars(abs(change))}.",
                                 "green" if change >= 0 else "red"))

    def worth(self, end):
        total = self.cash
        for t, n in self.shares.items():
            closes = [c for d, c in zip(self.days[t], self.close[t]) if d <= end]
            total += n * self.paused.get(t, closes[-1])
        return total

    def save(self, last_day):
        WALLET.write_text(json.dumps({
            "tickers": self.tickers, "last_day": last_day, "cash": self.cash,
            "shares": self.shares, "paid": self.paid, "orders": self.orders,
            "paused": self.paused}, indent=2), encoding="utf-8")


def just_holding(chip, start, end):
    """What the same money would be worth if you bought them all and did nothing."""
    total = 0
    for t in chip.tickers:
        run = [(d, c) for d, c in zip(chip.days[t], chip.close[t]) if start <= d <= end]
        total += START_CASH / len(chip.tickers) * chip.paused.get(t, run[-1][1]) / chip.open[t][run[0][0]]
    return total


# ------------------------------------------------------------------ how he talks

COLORS = {"green": "32", "red": "31", "yellow": "33", "bold": "1", "dim": "2"}
PACE = 0.0

FACE = r"""
       o
    .-----.
    | ^ ^ |    Hi, I'm Chip.
    |  u  |    I practice trading with fake money.
    '-----'    The chart tells me when. The company
    /[ C ]\    has to pass three checks first.
     d   b
"""


def paint(text, color):
    return f"\033[{COLORS[color]}m{text}\033[0m" if sys.stdout.isatty() or os.environ.get("FORCE_COLOR") else text


def say(*lines, pause=0.9):
    for line in lines:
        print("  " + line, flush=True)
        time.sleep(PACE * pause)


def heading(today, t):
    print()
    say(paint(f"{pretty(today)}  {name(t)}" + (f" ({t})" if t in NAMES else ""), "bold"))


def event(today, text):
    print()
    say(paint(pretty(today), "bold") + "  " + text)


def stop(message):
    print("\n" + message + "\n")
    sys.exit(1)


def name(t):
    return NAMES.get(t, t)


def money(n):
    size, unit = (1e9, "billion") if abs(n) >= 1e9 else (1e6, "million")
    return f"{'-' if n < 0 else ''}${abs(n) / size:,.1f} {unit}"


def dollars(n):
    return f"${n:,.0f}"


def pretty(d):
    d = date.fromisoformat(d)
    return f"{d:%b} {d.day}, {d.year}"


def add_days(d, n):
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


def days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def last_finished_day():
    """Yesterday in New York (close enough), so Chip never uses a half-finished day."""
    return ((datetime.now(timezone.utc) - timedelta(hours=5)).date() - timedelta(days=1)).isoformat()


# ---------------------------------------------------------------- the two modes

def replay(tickers, folder):
    end = last_finished_day()
    rows, loaded = company_rows(tickers, end, 3)
    if loaded is None:
        # The free sample isn't updated every day. Stop where its first report runs out.
        newest = [max(day(r["first_filed"]) for r in rows if r["ticker"] == t) for t in tickers]
        end = min(end, add_days(min(newest), 364))
    start = add_days(end, -364)
    prices = load_prices(tickers, add_days(start, -100), end, folder)
    chip = Chip(tickers, prices, rows)
    say(f"I'm going back to {pretty(start)} with {dollars(START_CASH)} of fake money.",
        f"I'll watch {', '.join(name(t) for t in tickers)} one day at a time.",
        "I only read reports that were already public on each day.")
    chip.live_through(start, end)

    print()
    say(paint(f"That's the year. {pretty(end)}.", "bold"),
        f"I bought {times(chip.buys)}, sold {times(chip.sells)} and skipped {times(len(chip.skips))}.")
    for when, t, why in chip.skips:
        say(f"Skipped {name(t)} on {pretty(when)}: {why}.", pause=0.4)
    say(f"My {dollars(START_CASH)} is now {dollars(chip.worth(end))} in practice money.",
        f"Buying all {len(tickers)} on day one and doing nothing: {dollars(just_holding(chip, start, end))}.",
        "No fees or taxes counted. One year proves nothing, and my checks can't predict a price.",
        "They only stop me from buying a company I know nothing about.")
    print()


def practice_today(tickers, folder):
    saved = json.loads(WALLET.read_text(encoding="utf-8")) if WALLET.exists() else None
    if saved and saved["tickers"] != tickers:
        stop(f"My saved wallet is for {', '.join(saved['tickers'])}.\n"
             f"Run me with those, or move {WALLET} somewhere else to start over.")
    end = last_finished_day()
    rows, loaded = company_rows(tickers, end, 2)
    prices = load_prices(tickers, add_days(end, -160), end, folder)
    newest = min(prices[t][-1][0] for t in tickers)      # the last day I have for everyone
    chip = Chip(tickers, prices, rows, live=True, saved=saved)
    if loaded is None:
        say("I'm using the free sample. It isn't kept up to date, so this is only for trying me out.",
            f"A free key fixes that, with no card: {FREE_KEY_PAGE}")
    elif days_between(loaded, end) > OLD_DATA_DAYS:
        stop(f"My company data stops at {pretty(loaded)}. That's too old, so I'm not trading today.")
    start = add_days(saved["last_day"], 1) if saved else newest
    if start > newest:
        say(f"Nothing new since {pretty(saved['last_day'])}. Run me again after the next market day.")
    else:
        say(f"Looking at prices up to {pretty(newest)}.")
        chip.live_through(start, newest, new=saved is None)
        chip.save(newest)
    print()
    say(paint("My practice wallet", "bold"), f"Cash: {dollars(chip.cash)}")
    for t, n in chip.shares.items():
        say(f"{name(t)}: {n:.2f} shares, paid {dollars(chip.paid[t])}", pause=0.3)
    for t, order in chip.orders.items():
        say(f"Waiting to {order} {name(t)} at the next open. Run me again after that day.", pause=0.3)
    say(f"Total: {dollars(chip.worth(newest))}, started with {dollars(START_CASH)}.")
    print()


def times(n):
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def main():
    global PACE
    p = argparse.ArgumentParser(description="Chip, a practice trading bot. Fake money only.")
    p.add_argument("mode", nargs="?", choices=["replay", "today"], default="replay")
    p.add_argument("--tickers", default=",".join(SAMPLE), help="for example AAPL,WMT")
    p.add_argument("--prices", metavar="FOLDER", help="use your own TICKER.csv price files")
    p.add_argument("--fast", action="store_true", help="don't pause between lines")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    PACE = 0.0 if args.fast or not sys.stdout.isatty() else 0.7
    tickers = list(dict.fromkeys(t.strip().upper() for t in args.tickers.split(",") if t.strip()))
    if not tickers:
        stop("Give me at least one ticker, like --tickers AAPL,WMT")
    print(paint(FACE, "green"))
    (practice_today if args.mode == "today" else replay)(tickers, args.prices)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  Okay, stopping.\n")
    except tv.TradevoDataError as problem:
        stop(f"I couldn't get the company numbers: {problem}")
