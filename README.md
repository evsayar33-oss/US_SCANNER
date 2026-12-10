# US Fundamental Shock Intelligence (FSI)
Independent research lab for US-listed equities. No brokerage credentials, order execution, PAPER/LIVE acceptance or investment recommendation.

## Scope
- Nasdaq, NYSE and NYSE American directory snapshots; exclude ETFs, test issues and identifiable warrants, rights, preferred shares, debt securities and units. Other exchanges/OTC excluded. Current membership is **not historical point-in-time membership**. Removed symbols remain in the research ring; actual delisted price history may be absent. Seed list is explicitly unverified if directory fails.
- Daily IWM (Russell 2000 ETF proxy) relative return, SPY/QQQ/VIX/dollar/gold/oil context. Broad size/turnover comparison; low liquidity defined by same rotating cohort lower 35% of prior median dollar volume, not the real order book. 80 equities per cycle plus due outcomes/fundamentals; 12 fundamental snapshots/cycle. All candidate symbols receive fair rotation.
- Two-year daily historical price archive; robust MAD anomalies, turnover, quiet pressure; 60 general rule variants, both directions, 1/3/5/10/20 sessions. Historical data is adjusted provider history, not vintage market data. Time holdout and issuer-group holdout; frozen CIK if known, name proxy otherwise.
- SEC EDGAR submissions, 8-K item classification, 10-K/10-Q, 20-F/6-K, equity ownership and issuance forms. XBRL year-over-year materiality at accession, no later filing used as preceding fact. SEC accepted timestamp is a source clock; actual capture time separately preserved. Historical filings are archival associations, never simulated live entries. Official form labels are not causal proof or news sentiment. SEC coverage is bounded rotating, not all filings; older submission archive pages not yet fetched.
- Yahoo quarterly financials, float, equity, valuation and news; GDELT limited fallback with cooldown. Separate source tiers; news leads are not official filings. No raw article or filing bodies committed.
- Prospective event/price candidates, index adjusted outcomes, matched cohort controls and 35/70/150 bps hypothetical costs. Short-side modeled outcomes not permission/locate evidence. PBO/DSR aligned opportunity proxy, ML chronological and unseen-issuer benchmark; insufficient data explicitly reported.
- Exploration/holdout/forward policy matches BIST V2: 20/12/8 sessions, 8/5/5 issuers, 30/18/12 measurements, 80% coverage; 70 bps base, 150 bps separate stress. Three independently matured positive blocks and breadth checks are research-only.
- Independent 15-minute radar on regular NYSE sessions, actual exchange calendar and DST; relative turnover + index-adjusted shocks. Not a strategy acceptance system. No alert on stale/partial coverage.

## Run and configuration
`python -m pip install -r requirements.txt` then `python -m unittest discover -s tests -v`.
`python fsi.py` and `python intraday.py`. GitHub Actions automatically runs FSI four weekday cycles plus main changes and intraday twice hourly during possible regular session.
Results: [FSI state](../../tree/fsi-state), [intraday state](../../tree/intraday-state), [Actions](../../actions).

Optional GitHub Actions secrets:
- `SEC_CONTACT_EMAIL`: your real reachable contact email for SEC fair-access User-Agent. No paid API key. If omitted, SEC is explicitly not configured; price/fundamental/nonofficial news research continues. SEC access must follow fair access, max published rate 10/sec; implementation caps at four requests/sec and stops on 403/429. No bypass.
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`: optional notification; signal only new repeated research candidates or sustained critical source issues; no notification on empty results.

SEC docs: https://www.sec.gov/search-filings/edgar-application-programming-interfaces ; https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data .
Exchange directory: https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs .
Price, news, borrow, short interest, full order book, actual fill and complete point-in-time delisted history are not guaranteed by free feeds. No live trade authorized. Model results can remain negative indefinitely.

## Evidence & capacity
Separate state branch, immutable receipts, independent workflows, bounded batches, dedup and older block summaries. State schema version is US-specific; no BIST historical evidence or secrets copied. Raw market candles not persisted. State cap explicit failure rather than silent loss. Real source smoke is verified by the first FSI run, not by synthetic CI.

Once SEC contact is configured, a bounded daily-index backlog additionally
prioritizes filings across all currently listed mapped companies alongside
the fair issuer rotation. Index dates only prioritize retrieval; submissions
acceptance timestamps determine event timing. The backlog and recent index
days persist; late/missing filings and SEC rate-limit states are visible.

Intraday partial coverage is explicitly logged. If IWM is fresh, the cohort
rotation advances even if individual securities are sparse/ineligible;
the 75% alert gate is unchanged. If IWM is unavailable, the cohort is
retried. Per-symbol usable/check counters are persistent.

## Continuous discovery engine (FSI_DISCOVERY_1)

The original 60 price rules and their evidence are unchanged. A separate
persistent frontier creates canonical, symbol-independent hypotheses from 32
technical/price/liquidity features and 24 event/fundamental features, eight
calculation methods (standard/robust z-score, percentile, relative change,
median/mean distance, slope and volatility-adjusted change), 10/20/40/60
observations, directional thresholds, both modeled directions and
1/3/5/10/20-session outcomes. It constructs one to four conditions with
AND, OR, majority or normalized mean-score combinations; missing feature
values are never imputed. FVG, Fibonacci midpoint, cloud and volume-weighted
price are OHLCV mathematical proxies, not direct order-book evidence.
Public provider data is daily for this discovery lane; existing intraday
radar is independent, not an exhaustive intraday strategy search.

The search is bounded and resumable; deterministic grammar permutation
does not materialize the Cartesian product. Each rule gets a canonical ID
regardless of condition order or parent. A fresh cycle generates 4 price
rules initially (adaptive 2–8 based on measured compute) plus 2 event
rules, tests rolling cohorts and spends a bounded budget retrying unfinished
rules. Each historical recipe freezes its own rolling two-year window and
development/holdout boundary. Duplicate issuer-symbol sample rows in that
window are not added twice. Three cohort cycles are an exploration sample,
not the entire market; insufficient samples wait and are revisited, not
counted as failures. Development-only success/failure generates alternative
direction, horizon, method and threshold hypotheses with parent provenance;
holdout results do not tune parameters. Positive candidates enter the same
existing forward settlement mechanism from genuine future observations.
Capacity-limited positives remain queued for rotating observation.

Fundamental/event recipes combine source tier, event family, materiality,
individual observed revenue/profit/EBITDA/debt/cash/equity/FCF changes,
float, valuation, price/liquidity and related-event counts. They are
registered only from actual timestamped events; missing current fundamentals
are not inferred from later reports. Event rules that lack evidence return
to the waiting queue. The existing archival official-disclosure association
research is separate; current snapshots are not historic fundamental data.

The report distinguishes generated recipes, evaluated windows, observations,
waiting, failure, forward candidates and capacity. Each generation/completion
is persisted in immutable FSI receipts; existing state is preserved. No
finite engine can enumerate every conceivable future indicator or arbitrary
mathematical formula; this grammar covers declared features, methods,
conditions and horizons gradually, within free compute and data constraints.
PBO/DSR for the original aligned rule panel remains separate; generated
rules use the existing independent holdout and prospective outcome checks.
No research status authorizes a trade.
