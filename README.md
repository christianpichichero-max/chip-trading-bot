# Chip, a practice trading bot

Most AI-built trading bots only look at the price. Chip also looks at the company. When the chart says buy, he asks three questions first, and tells you what he found.

1. Did it sell more than the year before?
2. Did it make a profit?
3. Did the business bring in cash?

One "no", or one missing number, and he skips the trade.

![Chip checks Apple, buys it, then skips Honeywell](images/chip-running.gif)

**It's fake money.** Chip never connects to a broker and can't place a real order. You can try him on Apple, Honeywell, Netflix, NVIDIA and Walmart with no account and no key.

## Try him: let your AI do the setup

Paste this into Claude Code, Codex or another AI that can run programs on your computer:

```text
Set up Chip, a practice trading bot, on my computer and run him.
The code is at https://github.com/christianpichichero-max/chip-trading-bot

1. Read README.md and chip.py first, and tell me in two sentences what the program does.
2. Make a new folder, put chip.py in it, and make a Python virtual environment there.
3. Install only these two packages: tradevodata and yfinance.
4. Run: python chip.py
5. Show me what Chip printed, and explain any skip in plain words.

Don't connect him to a broker. If something fails, show me the error before you change any code.
```

## Try him: do it yourself

You need Python 3.10 or newer from [python.org](https://www.python.org/downloads/). Open Terminal on a Mac, or PowerShell on Windows.

**Mac**

```bash
mkdir chip && cd chip
python3 -m venv .venv && source .venv/bin/activate
pip install tradevodata yfinance
curl -O https://raw.githubusercontent.com/christianpichichero-max/chip-trading-bot/main/chip.py
python chip.py
```

**Windows**

```powershell
mkdir chip; cd chip
py -m venv .venv; .venv\Scripts\Activate.ps1
pip install tradevodata yfinance
curl.exe -O https://raw.githubusercontent.com/christianpichichero-max/chip-trading-bot/main/chip.py
python chip.py
```

If Windows won't run the activate line, skip it and put `.venv\Scripts\python` in place of `python`, and `.venv\Scripts\python -m pip` in place of `pip`.

Chip goes back a year and lives through it one day at a time. It takes about two minutes. Add `--fast` to skip the pauses.

## What you'll see

This is real output:

```text
  Jun 3, 2026  Honeywell (HON)
  The chart says buy. The 20-day average price is above the 50-day average.
  That's only the price. Let me look at the company.
  Newest yearly report I can use: 2025, filed Feb 17, 2026.
    NO Did it sell more than the year before?    $38.5 billion -> $37.4 billion
   YES Did it make a profit?                     $4.7 billion
   YES Did the business bring in cash?           $6.4 billion
  Careful: the company has since changed its 2024 sales to $34.7 billion.
  The two years may not cover the same business. A person should look.
  So I'm skipping this one.
```

**Did he make money? No.** From October 31, 2025 to October 30, 2026, his $10,000 of practice money became $9,534. Buying all five on day one and doing nothing gave $10,193. The checks don't pick winners. They stop the bot from buying a company it knows nothing about.

**Your numbers won't match these exactly, and that's normal.** They come from a run on December 29, 2026. Yahoo Finance goes back and recalculates its old prices after dividends, splits and spin-offs, so a date can move by a day and the totals by a few hundred dollars. The year he replays also moves when the free sample gets newer reports, and with a key it always ends yesterday.

**If he stops instead:** when Yahoo doesn't answer, or sends only part of the prices, Chip tells you why and doesn't trade. He never fills in a missing price.

## Practice from today

```bash
python chip.py today
```

Chip looks at the latest finished market day, keeps his wallet in `chip_wallet.json`, and tells you what he's waiting to do. Run him again after the next market day. If you miss a few days, he catches up.

The free sample isn't kept up to date, so get a free key for this (see the next part). With only the sample, he'll refuse a company whose newest report is too old.

## Use other companies

This needs a key from [Tradevo Data](https://tradevodata.com/?utm_source=github&utm_medium=repo&utm_campaign=chip-bot).

- **Free key:** ten companies, the last 3 years and 250 requests a day. No card, and it doesn't turn into a paid plan. [Get a free key](https://tradevodata.com/free-key?utm_source=github&utm_medium=repo&utm_campaign=chip-bot). It covers the five above plus Amazon, Alphabet, Meta, Microsoft and Tesla.
- **Pro:** every company Tradevo Data covers, for $29 a month.

Save the key on your computer. Don't paste it in a chat or put it in the code.

```bash
export TRADEVODATA_API_KEY="your key"        # Mac
```

```powershell
$env:TRADEVODATA_API_KEY="your key"          # Windows
```

That lasts until you close the window. Then:

```bash
python chip.py --tickers AMZN,GOOGL,META,MSFT,TSLA
```

Chip asks for up to three reports per company and saves the answers for the day, so running him again the same day costs no extra requests.

## Teach him a new check

Checks are short. This one asks if the company owes less in the next year than it has on hand:

```python
def can_pay_its_bills(now, before):
    """Can it cover this year's bills?"""
    return now["CurrentAssets"] > now["CurrentLiabilities"], money(now["CurrentAssets"])

CHECKS = [sales_grew, made_profit, cash_came_in, can_pay_its_bills]
```

Try it and see what he does with Apple and Walmart. A "no" isn't always bad news, and that's the point of looking.

You can use any of these numbers: `Revenue`, `NetIncome`, `OperatingCashFlow`, `Assets`, `StockholdersEquity`, `EPSDiluted`, `DilutedShares`, `GrossProfit`, `OperatingIncome`, `PretaxIncome`, `IncomeTaxExpense`, `CapitalExpenditures`, `CashAndCashEquivalents`, `CurrentAssets`, `CurrentLiabilities`, `NetPPE`.

If a company doesn't report a number, Chip skips the trade instead of guessing.

## The rules he follows

- **Buy:** the 20-day average price rises above the 50-day average, and the company passes every check.
- **Sell:** the 20-day average falls back below the 50-day average. The company checks never make him sell.
- **No peeking:** he only reads reports filed before that day, uses the numbers as first reported, and trades at the next day's opening price.
- **Old reports:** if the newest yearly report was filed more than 380 days ago, he skips.
- **Strange prices:** if a price moves more than 40% in a day, he stops trading that stock. It's often a split or a spin-off. Honeywell did both on June 29, 2026. Yahoo has since adjusted Honeywell's older prices for that, so you may not see him stop there.

## What he can't do

- He can't predict prices. A profitable company's stock can still fall.
- He counts no fees, taxes or price slippage.
- Yearly numbers change once a year. They suit bots that hold for weeks or longer, not fast trading.
- The five free companies are big survivors, so a test on them looks better than real life. Tradevo Data covers US companies that still file with the SEC, not ones that stopped.
- He has no idea about news, debt, or whether a price is fair.

Prices come from Yahoo Finance through [yfinance](https://github.com/ranaroussi/yfinance), which is meant for research and personal use. You can use your own price files with `--prices FOLDER`, one `TICKER.csv` each, with the columns `date,open,close`.

## Showing Chip in a video?

Go ahead, no need to ask. The replay fits in about two minutes, and the Honeywell skip in early June is the part worth pausing on.

---

Made by [Tradevo Data](https://tradevodata.com/?utm_source=github&utm_medium=repo&utm_campaign=chip-bot), which sells the company data he uses. The code is free under the MIT license. This is information, not investment advice.
