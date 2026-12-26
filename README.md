# Stock Arena

Research lab on the S&P 500: a daily factor ranking, a set of rule-based portfolios run as a real forward test,
news and SEC filings read by LLMs, and portfolios whose new buys are reviewed by Claude with written rules.
Live site: https://stockarena.netlify.app

**Not investment advice.** Everything here is a research experiment and a forward test. Past or simulated results
do not predict future results.

## What it does

- **Data**: prices (Yahoo Finance via yfinance), company filings, insider trades and buybacks (SEC EDGAR),
  US Congress trades (House/Senate disclosures), macro series (FRED), S&P 500 membership (Wikipedia).
- **Ranking**: value, quality, momentum, low risk, growth, analyst upside, plus a "smart money" bonus.
- **Portfolios**: monthly and event-driven rules, each a $100k paper account with a real forward test from its start.
- **LLM**: daily market brief, 8-K earnings scores, buyback checks (Groq / Gemini / OpenRouter, optional).
- **Claude portfolios**: new buys are rated by Claude Code from a card with only the data known on the signal date.

## Layout

| Folder | What |
|---|---|
| `src/collect` | downloads (prices, EDGAR, Congress, short interest) |
| `src/rank` | factor ranking and its history |
| `src/portfolio` | portfolio engines and forward-test states |
| `src/export` | JSON for the site |
| `src/orchestrate/run_daily.py` | the daily run (one command) |
| `web/` | the static site (HTML/JS); the generated JSON is not in this repo |
| `.github/workflows/daily.yml` | the scheduled run on GitHub Actions |

The data (history, portfolio states, site JSON) live in a separate private repository, checked out in `store/`;
`data/` and `memory/` are links to it. You start your own history from the day you switch it on.

## Run it

```
pip install -r requirements.txt
cp key.env.example key.env      # at least EDGAR_UA
python -m src.orchestrate.run_daily
```

The first run downloads several years of prices and filings (one to two hours). Without LLM keys the brief and
the LLM scores fail and are listed in `data/llm_errors.json`; ranking and portfolios are still produced.

Price data come from Yahoo Finance for personal research use: check Yahoo's terms before redistributing them.
