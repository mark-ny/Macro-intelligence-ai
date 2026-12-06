# Macro Intelligence AI

Institutional-grade macro intelligence for Gold (XAU/USD) and Nasdaq (NQ) —
Treasury yields, interest-rate expectations, macro news, DXY, ICT price
action, and an AI decision layer, on a free-tier infrastructure stack.

## Status — every module implemented

| # | Module | What it does |
|---|---|---|
| 1 | Treasury Intelligence Engine | 3M-30Y par yields + 10Y-2Y / 10Y-3M spreads from FRED |
| 2 | Interest Rate Intelligence Engine | Fed funds rate, SOFR, and a 2Y-yield-derived rate-expectation signal |
| 3 | Economic News Intelligence Engine | Currents API headlines (keyword sentiment) + FRED release calendar |
| 4 | DXY Forecast Engine | FRED broad dollar index + a disclosed OLS trend forecast |
| 5 | ICT Analysis Engine | Swings, fair value gaps, liquidity sweeps, structure shifts, order blocks |
| 6 | AI Decision Engine | Transparent rules-based synthesis of every module above |
| 7 | Historical Learning Engine | Grades past AI decisions against what price actually did |
| 8 | Dashboard | Live summary of every module |
| 9 | User Authentication | Supabase email/password (browser client + SSR session refresh) |
| 10 | Settings | Risk tolerance, watchlist, theme — direct-to-Supabase, RLS-scoped |
| 11 | Notifications | In-app only (see "Honest limits" below) — no email/SMS/push |
| 12 | Performance Analytics | Win rate, average PnL, max drawdown |
| — | **Top-Down Analysis** *(added)* | Big Picture / Intermediate / Short-Term framework — see below |

Nothing here is a mock — every module hits a real free API or reads real
rows a scheduled job put in Supabase. Where a method is intentionally
simple (the DXY forecast, the AI Decision Engine's scoring, the news
sentiment tagging), the code and this README say so directly rather than
implying more sophistication than is actually there.

## Top-Down Analysis

The classic three-perspective framework, added as its own module
(`/top-down`) on top of the 12 above — narrowing from macro to execution:

**Big picture**
1. Macro market analysis — inflationary / disinflationary / deflationary,
   from FRED's CPI (CPIAUCSL) year-over-year trend
2. Interest rate analysis — higher / lower / unexpected-change / steady,
   extending the Rates engine's 2Y-vs-funds-rate read with a check for a
   discrete recent Fed move that contradicts what was priced in beforehand
3. Inter-market analysis — a free broad commodity index (IMF's Global
   Price Index of All Commodities via FRED, `PALLFNFINDEXM` — the same
   kind of official free proxy DXY already uses) plus USDX (reusing the
   DXY engine's own trend read)
4. Seasonal influences — monthly average return and win rate computed
   directly from our own stored price history, not a lookup table

**Intermediate**
1. Top-down analysis — monthly, weekly, and daily structural bias, by
   resampling our stored daily bars and rerunning the exact same
   swing/market-structure-shift detectors the ICT engine uses on daily
   bars — one method, three lenses
2. COT data — CFTC's Commitment of Traders report (Legacy Futures Only),
   pulled from their public Socrata API. No key needed.
3. Market sentiment — combines News engine headline sentiment with COT
   net-speculator positioning into one read

**Short-term**
1. Correlation analysis — 60-day return correlation across Gold, Nasdaq
   (QQQ), USDX, and the 10Y Treasury yield
2. Time and price theory — previous day/week/month high-low levels (the
   real "price" component) plus a day-of-week return tendency (the
   honest "time" component our daily-bar data supports — true ICT
   kill-zone timing needs intraday bars, a paid tier; see the ICT engine's
   own scope note)
3. IPDA — the Interbank Price Delivery Algorithm concept, operationalized
   as rolling 20/40/60-day high-low ranges with today's close classified
   against each one

No new API keys needed for any of this — it's built entirely on FRED
(already have a key), the CFTC's free public API, and our own stored
data. One infrastructure change came with it: ICT and Historical Learning
used to call Twelve Data live on every refresh; both now read from a
shared `market_prices` table (populated by `POST /api/market-data/refresh`)
so Twelve Data only gets hit once per cycle instead of twice-plus.

## Honest limits — read this before you rely on any of it

- **Notifications are in-app only.** They're rows in a `notifications`
  table you see when you open `/notifications`. There is no email, SMS,
  or push delivery wired up — adding one (e.g. Resend's free tier for
  email) is a clean follow-on, not part of this build.
- **NQ is proxied with QQQ.** Real Nasdaq-100 futures data is a paid feed
  on every provider with a free tier we found. QQQ (the Nasdaq-100 ETF)
  moves with the same underlying index and is what the ICT and
  Historical Learning engines actually analyze for "NQ."
- **The DXY forecast is a disclosed linear trend extrapolation** (OLS fit
  + confidence band from the residual spread), not a proprietary model.
  It's the honest baseline any real forecasting effort gets compared
  against.
- **The AI Decision Engine is a rules-based weighted score, not an LLM
  call or a trained model.** Every weight is a constant in
  `ai_decision_service.py` you can read and change. An optional
  LLM-generated rationale is sketched (commented out) at the bottom of
  that file — it needs your own paid Anthropic API key, so it's opt-in.
- **News sentiment is a keyword heuristic**, not NLP. It counts hits from
  a small positive/negative macro lexicon.
- **ICT timeframe is daily bars.** Intraday (1H/4H) ICT setups are more
  true to how the methodology is usually traded, but polling that
  frequently needs a paid market-data tier — daily is what fits inside
  Twelve Data's free 800-requests/day budget alongside everything else.
- **The "CRB index" is FRED's Global Price Index of All Commodities**,
  an IMF-sourced broad commodity proxy — not a license to the actual
  Refinitiv/CoreCommodity CRB Index, which isn't free.
- **COT data matches contracts by a `LIKE` pattern** on the CFTC's market
  name field (e.g. `%GOLD%COMMODITY EXCHANGE%`), not an exact string, since
  the exact naming can vary by report vintage — check `cot_positioning.market_name`
  after your first refresh to confirm it matched the contract you expect.
- **Seasonality and correlation confidence scale with however much price
  history Twelve Data actually returns** on the first `market-data/refresh`
  call — more years sampled means a more meaningful monthly average, and
  `years_sampled` in the API response says exactly how many you have.
- This is decision-support software, not financial advice — see the
  footer disclaimer that appears on every page.

## Stack

Next.js 16 (App Router) + TypeScript + Tailwind + TradingView Lightweight
Charts · FastAPI · Supabase (Postgres, Auth, Realtime) · Render (backend
hosting, free) · Vercel (frontend hosting, free) · GitHub Actions (CI +
scheduled refresh).

**Free-tier realities worth knowing:**
- Render's free web service sleeps after 15 minutes idle (30-60s cold
  start). The scheduled-refresh GitHub Action pings it hourly, which
  doubles as the data refresh.
- Supabase free projects pause after 7 days with no API requests — same
  hourly ping prevents that.
- Vercel's Hobby plan is personal/non-commercial use only per its Terms
  of Service — fine here, Pro ($20/mo) only if this gets monetized.
- Render's free Postgres is *not* used — Supabase is the only database.

## Local development

**Prerequisites:** Python 3.12+, Node 22+, and four free accounts/keys:
[Supabase](https://supabase.com),
[FRED](https://fred.stlouisfed.org/docs/api/api_key.html),
[Twelve Data](https://twelvedata.com),
[Currents API](https://currentsapi.services).

**1. Supabase** — create a project, then run all five files in
`supabase/migrations/` **in order** (0001, 0002, 0003, 0004, 0005) in the SQL
editor. Copy the Project URL, `anon` key, and `service_role` key from
Project Settings → API.

**2. Backend**
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in every key from the Prerequisites section
uvicorn app.main:app --reload
```
Seed every table once, in dependency order (the scheduler does this
automatically afterward, but the tables start empty):
```bash
TOKEN="<value of REFRESH_TOKEN in your .env>"
for m in treasury rates dxy news market-data ict top-down ai-decision history performance notifications; do
  curl -X POST "http://localhost:8000/api/$m/refresh" -H "X-Refresh-Token: $TOKEN"
done
```
Run the test suite: `pytest -v` (uses respx to mock every external API —
no real keys or network access needed for tests to pass).

**3. Frontend**
```bash
cd frontend
npm install
cp .env.example .env.local   # Supabase URL + anon key + backend URL
npm run dev
```
Open http://localhost:3000. Sign up for an account (top-level `/signup`)
to see Settings and Notifications — everything else is public-read.

## Deploying

- **Backend → Render:** New → Web Service → connect this repo → Render
  auto-detects `backend/render.yaml`. Set every env var from
  `backend/.env.example` in the Render dashboard.
- **Frontend → Vercel:** Import this repo → root directory `frontend` →
  set the three env vars from `frontend/.env.example`.
- **GitHub Actions:** add repo secrets `BACKEND_URL` (your Render URL) and
  `REFRESH_TOKEN` (must match the backend's env var) so
  `scheduled-refresh.yml` can run the full refresh chain hourly.
- After the first deploy, run the same seed loop from step 2 above once
  against your live `BACKEND_URL` — the hourly schedule takes it from
  there.

## Where to go from here

The obvious next layer, roughly in order of effort: real push/email
notification delivery, intraday ICT timeframes (needs a paid data tier),
an LLM-generated AI Decision rationale (needs `ANTHROPIC_API_KEY`, sketch
already in `ai_decision_service.py`), and OAuth login alongside
email/password. None of these are required for the app to work end to
end today.


## Stability migration 0005

Before deploying the backend, back up the database and apply migration 0005.
It preserves older outcomes and learning records as evaluation version 1.
Version 2 measures forecasts from the next completed session close to a fixed
later close; historical metrics and history views exclude version 1, whose
results are not comparable. Existing completed decisions are not automatically
regraded. Forecast returns are not trading-account returns. ICT reward logging
does not train a model. Migration stops if existing natural keys are duplicated;
resolve those conflicts without deleting data blindly. Set REFRESH_TOKEN to a
random secret of at least 32 characters in both backend and GitHub Actions.

## AI assistant (OpenRouter)

Set `OPENROUTER_API_KEY` in Render, with `OPENROUTER_MODEL=nvidia/nemotron-3.5-super-vl:free`. The assistant uses the OpenRouter chat-completions API and read-only dashboard tools. Paid model IDs are rejected. The default single-process budget is 45 upstream calls per rolling day and 15 per minute, including tool rounds; provider/account limits still apply and local counters reset when the service restarts. Do not expose the key in frontend variables. No Gemini SDK or key is required.

## Production data integrity and macro monitor

The freshness dashboard reports observation dates, not live quote availability. The new macro monitor uses FRED series DFII10, VIXCLS, BAMLH0A0HYM2, PCEPILFE, UNRATE, PAYEMS, ICSA, WALCL, GDPC1. Observations may be revised; do not use this data for vintage-aware backtests. The monitor is not a new weighted trade signal. Apply migration 0007 before deployment; it also provides the service-role-only rolling OpenRouter request quota, which survives backend restarts. Legacy decision outcomes remain preserved while the historical evaluator can grade v2 records.

## Prospective research model

Migration 0008 stores immutable, completed-daily-bar research forecasts. The candidate combines real-yield, volatility, credit, dollar and multi-timeframe structure heuristics, with an asset-specific weighting and missing-data gate. It runs in shadow mode: no production decision or executed trade is changed. The baseline and candidate are evaluated using identical future five-session returns. No historical macro revisions are passed off as point-in-time training data. Daily ICT forecast snapshots are recorded separately from detector events and graded after the existing ten-session horizon. Neither model is a trained RL agent or calibrated probability estimator.

## Intelligence suite (migration 0009)
The lab compares Fed target midpoint, ECB deposit rate and official daily BoE Bank Rate. Same-date net liquidity proxy: (WALCL - WDTGAL)/1000 - RRPONTSYD, in USD billions. Economic expectations must be supplied with a source before release through the protected operator API; no consensus is available from the existing free calendar. Actuals must be supplied after release. Fifteen-minute bars are bounded to 480 per asset per refresh and retained for 45 days; provider entitlement is unverified until live refresh. All kill-zone windows use New York time, and incomplete QQQ/Gold sessions are labelled incomplete. Power of Three, inverse FVG, balanced range and breaker candidates are descriptive heuristics. Specialist agents are deterministic evidence modules, not autonomous traders.

## Research, paper portfolio and administration (migration 0010)
Apply migrations 0008–0010 before production deployment. The research lab trains a bounded NumPy logistic model on completed daily price bars only, saves parameters once per asset/day, and evaluates it with chronological walk-forward refits and matured labels. No claim of trained RL, no automatic promotion, and no macro historical vintage data. The shared paper portfolio starts with virtual $10,000, fixed $500 notionals, one active position per asset, 10 bps round-trip assumed costs, next completed close and five-session exit. Scenario shocks are user-defined hypothetical exposure arithmetic. Administrator privileges require an authenticated Supabase account with server-set app_metadata.macro_admin=true; never use user_metadata or publish the refresh token. The owner must assign the role in trusted administration tools after identifying the correct account. The admin console records sourced expectations and actuals, monitors configuration presence, refresh reports and freshness. Notifications include per-user/day deduplicated data-health alerts and an opt-out preference. No provider secrets are exposed or stored in the browser. Intraday data availability, trained model results, admin role assignment, end-to-end production checks and dependency lockfile remain release gates.

The UK policy rate uses the Bank of England's official IUDBEDR CSV series, not the FRED historical BOERUKM series ending in 2017. Missing, malformed and stale downloads fail explicitly; no synthetic policy values are generated. The importer needs no new credentials. The live download must be validated after deployment.

## Final research and authentication release checks

Offline Q-learning is a separate sequential, delayed-fill, position-aware research strategy. Fixed-size Q-tables are trained on completed daily price paths and stored in adaptive_model_runs; no automatic promotion or real orders. Forward evidence for macro-ICT shadow forecasts requires at least 60 non-overlapping matured windows and independent review; even passing the descriptive gate does not establish profitability. Existing paper trading continues to use the shadow model, not the RL output.

The signup page enforces a 12-character passphrase and queries the Pwned Passwords range API with only a SHA-1 prefix and padding. It fails closed on unavailable checks. This is a UI safeguard, not Supabase's server-enforced paid-plan leaked-password protection; direct Auth API signup is not covered. Configure the strongest available server-side password policy in Supabase Auth. Do not disable password confirmation or weaken existing account protection. Existing passwords are not inspected.

The Generate reproducible dependency locks workflow resolves real npm dependencies and Python 3.12 Linux wheels, checks Python hashes, and writes a review branch (not main). Merge that reviewed branch after CI; npm ci and hash-verified pip installs then become active. Render's dashboard build command also needs to use the lockfile after merge. The Python lock is Linux/Python 3.12 specific.

For administrator provisioning, the owner must identify the exact intended existing Supabase Auth account. Set only server-controlled app_metadata.macro_admin=true, preserving other metadata; sign in again. Never assign this role based on user_metadata, an assumed email or a client request. The Authenticated dashboard smoke test requires separate dedicated ordinary and admin test accounts and TEST_USER_EMAIL, TEST_USER_PASSWORD, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD in GitHub Actions secrets. Run manually after production deployment; no test changes user settings or creates trading records. Do not use a personal password or commit credentials. Database-role checks do not substitute for live browser sign-in.

Trained supervised and RL-from-flat forecasts also receive independent prospective five-session diagnostic records against a 20-session momentum baseline. The RL diagnostic is not a forward evaluation of the sequential policy, which remains an offline research model.

The new CI also runs on fix/upgrade/maintenance branch pushes. Lock generation and authenticated production smoke jobs are restricted to main; test credentials are supplied only to the validation and test steps. CPU-intensive Q-learning runs in a worker thread, with a bounded 1,600-observation history.

After the generated lockfiles are merged, backend/requirements.in is the direct dependency manifest. The existing Render command `pip install -r backend/requirements.txt` installs exclusively from the hash-verified lock, so no dashboard build-command change is necessary. CI requires both lockfiles. Update the manifests via reviewed changes and regenerate locks through the maintenance workflow. The backend lock targets Linux x86_64 with Python 3.12; developers on other platforms need a separate compatible lock.

## Password recovery setup

Login now links to /forgot-password. Supabase sends its standard recovery email; the PKCE callback /auth/recovery exchanges the one-time code and redirects to /reset-password, which verifies the recovered account before showing a new password and confirmation form. The same browser must request and open the link. Password updates use the existing minimum length and known-exposure check, then attempt global sign-out. No existing password or role is changed by requesting a link.

Required hosted Auth configuration: in Supabase Authentication > URL Configuration, set Site URL to https://macro-intelligence-ai.vercel.app and add the exact redirect URL https://macro-intelligence-ai.vercel.app/auth/recovery. Keep the default recovery email template link {{ .ConfirmationURL }}. If using a custom SMTP provider, configure sender and SMTP credentials directly in Supabase; the default service only delivers to authorized project-team addresses and is rate limited. Do not invite application users to the Supabase organization to work around email limits. Verify email delivery with an authorized test mailbox and perform a real reset before declaring recovery fully operational.

## Institutional research upgrade

The /institutional workspace adds 20 FRED series for central-bank assets, FX, bond term premium and inflation compensation, financial conditions, recession diagnostics, CPI, production, money stock, equity index and TIC foreign net securities transactions. Current releases only; no look-ahead macro backtests. BoE and PBoC balance-sheet connectors are explicitly unconnected until a reliable source is validated. Balance sheets retain native units; the breadth statistic is not total global liquidity. The US recession series is a smoothed coincident estimate, not a forward probability; the CPI run-rate is not a forecast. Actual OIS/futures policy expectations, forward recession forecasts and complete global capital flows remain separate data/validation work.

Four immutable prospective challenger records per asset/day share a five-session horizon and the same current production-rule baseline: regime-weighted macro, multi-timeframe momentum, separately calibrated price classifier, and guarded consensus. The classifier uses purged chronological training, calibration and held-out test segments; Brier score and reliability bins are recorded, not marketed as proven future accuracy. Regime weights are heuristics; model drift uses predeclared paired non-overlapping window comparisons. Deteriorating candidates are excluded and a deteriorating consensus abstains. No automatic promotion, no live trading. Intraday bars are used only as fresh contiguous live factors, not historical intraday training data. Daily model training and hourly evidence grading are integrated into the existing protected workflow. Existing research tables and model storage are reused, with versioned rows and unchanged RLS. No new keys or schema migration needed. Validate new feeds, CI and first production run before release acceptance.

## Price-action-first governing policy

Price evidence has the directional budget: 30 structure, 20 liquidity, 15 higher timeframe, 15 intermarket and 10 price-based learning. Macro (8) and event-risk (2) are contextual budgets only, not signed votes. Fresh confirmed swing break, mapped unswept target, coverage and alignment are required; conflicting higher-timeframe structure causes abstention. Intermarket factors use broad USD and S&P cash-index close comparisons, not true SMT futures. The existing primary decision API now stores version price-action-first-v1, including invalidation and target levels. Prior primary records remain untouched; historical aggregate metrics spanning policy changes must not be interpreted as the new policy's track record. Versioned research compares the price-first policy against the former rules; legacy pending forecasts continue grading. New paper positions follow the price-first model while existing positions finish unchanged. New competition versions use the price-first policy as champion and cannot reverse it. News never independently sets bias. No new dependency, provider key or migration required. Tests must pass before merge; live forecasts need prospective evidence before performance claims.

Hourly refresh now requires market-price ingestion for directional computation; supplementary provider failures remain visible as a failed overall refresh, but do not prevent the primary price decision from running. Recent contiguous 15-minute price structure may weaken or confirm higher-timeframe context; opposing weekly/monthly structure always abstains. The decision page shows actual dated break, invalidation, liquidity and coverage fields.

## Advanced ICT, specialist desk and strategy laboratory

New pages /ict-workspace, /research-desk and /strategy-lab. The completed daily OHLC workspace delays pivots until confirmation, classifies confirmed breaks, ranks unswept liquidity, tracks FVG/IFVG and displacement-linked order block candidates, maps dealing ranges and provider-bar opening gaps, and shows chart overlays. Opening gaps are not verified futures NDOG/NWOG; quarterly opening price is not predictive quarterly theory. QQQ/SPY and spot gold/SLV (silver ETF) are proxy pairs; daily matched-extreme divergence is not true synchronized futures SMT. Peer refresh uses two extra Twelve Data requests per UTC day after successful fetch; entitlement must be verified in production. Missing peer data stays unavailable and never sets direction. Existing PO3 requires complete session coverage.

Eight deterministic specialist roles plus a chief strategist produce immutable daily price-first reports. Macro/news are context only. The existing quota-controlled OpenRouter assistant can retrieve the chief report, but scheduled agents are deterministic, not independent LLMs. New simulated portfolios compare structure-target, scaled-exit and displacement-filtered strategies, each with independent $10k cash, 0.5% planned risk and 10% notional cap per position. Next eligible daily open, adverse slippage, explicit fees, stop-first ambiguous daily candles, partial take-profit then next-bar break-even, ten-session max hold, persistent fill journal. Gaps can exceed planned risk. No live orders. Metrics are realized-only, ratios unannualized per closed trade and bootstrap conditional on at least 20 observations; not robust forward proof. Earlier paper portfolio remains unchanged. Additive migration uses backend-only service grants and RLS. Scheduled refresh writes desk snapshots and updates strategy positions; verify first production run after CI. No new paid subscriptions.

Portfolio catch-up advances all assets in chronological date order. Entry sizing uses realized P&L from strictly earlier exit dates and reserves capital for same-day exits; later profits cannot fund earlier entries.

Peer feed repair: XAG/USD failed during production refresh 46954004501; use SLV as a clearly labeled silver ETF proxy instead. Peer reads and daily fetch deduplication filter by exact symbol to avoid mixing instruments. A failed replacement remains a reported provider failure; no synthetic values or success masking. HTTP status diagnostics omit credential-bearing URLs. Verify SLV entitlement in the first post-merge refresh.

## AI Trading Academy and historical market replay

The academy (`/academy`) runs a bounded one-time immutable experiment per asset/version (price-academy-v1) via the existing protected refresh workflow, using stored daily OHLC and the existing adaptive_model_runs table. Three fixed price-only strategies compete on the first 70% of chronological history, requiring 20 completed positive-net development trades; a frozen selection is evaluated on the remaining 30%. No candidate is selected using holdout results. Historical simulation excludes macro/news, current trained weights and peer feeds that lack historical coverage; it uses the same causal swing/liquidity policy with reduced inputs and explicitly reports unresolved trades. The last ten bars of fixed segments are reserved for closing positions. Ten curriculum gates report observed skills and evidence rather than pretend mastery; intermarket history, independent sequential RL prospective validation and advanced research review remain prerequisites. No autonomous live promotion or artificial increase in training level. The version must change only for a documented new experiment with genuinely unseen data; historical stored bars may be revised, so this is not a point-in-time vendor archive.

The replay workspace (`/market-replay`) supports date and strategy selection, 180-bar warmup, up to 90 daily candles, previous/next controls, prefix-local market thesis and simulated journal. Each response exposes only bars through the requested cursor. No future price or outcome is returned, and replay does not mutate production portfolios. The daily replay is not intraday tick execution or vintage macro replay. Existing research tables and quota limits are reused; no new paid providers or migrations. Test and verify the first academy snapshots after deployment.

Academy timeout repair: production run 46957809609 reached the 180-second request deadline after saving Gold. The refresh now runs each asset separately, shares prefix analysis between development strategies, skips expensive secondary features only when a confirmed structure is absent (necessarily neutral), and uses ISO date parsing for OHLC resampling. Existing versioned snapshots remain untouched; no thresholds, costs or training/holdout boundaries are changed. Replay CPU work runs off the async event loop. Verify Nasdaq's missing snapshot and post-merge refresh before marking the issue resolved.

Completed daily feed repair: refresh 46959907546 rejected Gold with an unspecified ValueError before analysis. Existing stored history has more than 1500 completed rows per asset. Established histories now request a 60-bar overlapping refresh; full history is still requested for bootstrap/stale coverage. Today's unfinished candle is excluded before parsing OHLC; only exact duplicates are collapsed, conflicting duplicates/invalid completed OHLC/future dates/stale data/missing overlap fail closed. Transient transport/validation failures receive one bounded retry, but provider rejection/quota does not. No old stored prices are substituted to claim a successful refresh. Freshness and stored-bar reads exclude current UTC-day rows. Diagnostics contain safe error identifiers. The exact original rejected candle was not logged and cannot be recovered from that run. Verify production refresh before proceeding to Telegram.

Follow-up to refresh 46961118193: the new diagnostics confirmed FutureDailyCandle for XAUUSD. Twelve Data daily dates follow exchange/local market dates; request an explicit exclusive end_date equal to the current UTC date (https://support.twelvedata.com/en/articles/5214728-getting-historical-data). Keep the independent future-date rejection, incomplete-candle exclusion and overlap checks unchanged. Live response verification is required after merge; the exact provider timestamp was not recorded.

## Telegram price-action opportunity alerts

Set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` and `TELEGRAM_ALERTS_ENABLED=false` in the Render backend environment. Create your bot with @BotFather, then either start the bot in a private chat and use its numeric chat ID, or add it as a posting administrator to your Telegram channel and use @channelusername (or numeric channel ID). Never paste tokens into a browser URL, source code or chat. In /admin, send a connection test with automatic alerts still disabled. After receiving the test, set TELEGRAM_ALERTS_ENABLED=true in Render. Test messages are limited to one attempt per UTC hour. Official API: https://core.telegram.org/bots/api#sendmessage.

The hourly protected workflow sends only fresh price-first A/B research-desk setups agreeing with the current primary policy, with continuous completed 15-minute coverage from the report and at most 45 minutes since the latest close. It uses the observed close as an entry reference, a nominal 1.5R adverse entry boundary, protective swing SL and up to three unswept liquidity targets. The first TP must meet 1.5R before fees/spread; already touched stop/target, missing, conflicting, stale or invalid data suppresses delivery. Both Gold and QQQ proxy are labeled; never use the ETF prices as NQ futures execution prices. These are conditional research opportunities, not live orders or validated profitability. No faster scans or automatic follow-up exit messages in this release. One delivery claim per asset and daily observation; ambiguous or failed attempts remain in the journal and are not automatically retried. No guarantee of delivery or execution timing. Database migration applied with RLS and service-only grants. No paid dependency or new market data API calls. Verify real bot delivery after configuring credentials.

## Terminal, Telegram lifecycle and continuous price learning

Home now renders the institutional terminal; the previous dashboard is preserved at /overview. /terminal is also available. Select Gold or QQQ proxy, 15-minute/daily/weekly/monthly stored charts, daily liquidity overlays, current conditional candidate, dated desk context, clock and paper risk cards. Watchlist focus/timeframe are stored locally. This is not a live exchange terminal. /continuous-learning shows immutable model cohorts and observed failures.

Telegram follow-ups are based only on completed 15-minute candles strictly after the confirmed original send. Entry-zone touch is not a fill. Simultaneous entry and SL/TP invalidates the observation without inferring execution order; simultaneous stop and TP after entry is marked ambiguous. Targets and optional break-even review, entry expiry and missing coverage have persistent events. Tracking ends after 24 hours, and missing intervals (including unmodeled session breaks) are marked unknown rather than guessed. Unique delivery claims prevent duplicates; failed/uncertain sends are not retried. Signals created before this feature without a destination fingerprint are not retroactively monitored. Changing token or destination does not forward the old destination's lifecycle. Optional TELEGRAM_REPORTS_ENABLED=true sends deduplicated daily and Monday weekly summaries of recorded opportunity statuses, not actual P&L. Private commands /signals, /bias, /performance, /status require a numeric positive private chat ID and a separate 32–256 character URL-safe TELEGRAM_WEBHOOK_SECRET. Admin register-webhook uses fixed production HTTPS endpoint, discards old pending updates, and validates the Telegram secret header and exact private chat/sender. Never reuse a bot with another webhook unless intended. No secret in frontend or source. Cadence remains hourly to avoid new free-tier feed costs.

Continuous learner uses 5/20/60 daily-session horizons, volatility/trend-efficiency regimes, position state, causal confirmed-structure action mask and deterministic Q-learning. Historical 70/30 method diagnostic is explicitly not independent evidence. Frozen full-prefix artifact includes Q table, training hash and context; evaluates once on the first 31 completed bars strictly after freeze UTC date, with delayed close execution and turnover costs. No current production weights or signals changed. After evaluation, retrain only after 60 new observed bars; all prior artifacts preserved. Loss counts describe observed reward conditions rather than proven causality. Independent review required; true multi-timeframe intraday learning, strategy discovery, production promotion/rollback and robust provider-vintage history remain outstanding. Additive migration already applied with backend-only access. Verify CI and production cohorts; no new paid provider.


## Phases 12–14: intraday research, ICT radar and supplemental scans

The new /intraday-research page shows data coverage, learning status, rule competition and scan usage. Six ICT-inspired operational definitions: Turtle Soup false break, Silver Bullet New York windows, Judas Swing session-window false break, OTE retracement, 2022 sweep/displacement/FVG, and simplified market-maker reversal. They are research heuristics, not canonical certifications. Radar uses completed contiguous 15m prices and cannot change production alerts. Complete 1h/4h UTC buckets require all constituent 15m observations; partial buckets are excluded. At least 1,200 bars and 200 aligned feature bars are required. At most 2,400 bars per fit. Q-learning uses 15m/1h/4h trends, volatility and exposure, higher-timeframe alignment, delayed close execution and 5bps per turnover. Gap exposure is charged at the next observed close and blocks shadow approval. The 48 fixed combinations of six patterns, next-open/retrace entry, two stop widths and two target-R multiples compete on the first 70% only. One may be selected and frozen. Targets cannot extend beyond the mapped price objective. Historical holdout is a method diagnostic, not independent evidence. Frozen artifact and context are tested once on 320 strictly post-freeze 15m observations; retrain after 640 new bars. Stored provider prices are not an immutable market-vintage archive. No production weight changes. Admin shadow selection requires positive prospective cost-adjusted return above baseline, 100 valid steps, 30 exposed steps, no exposed gaps and no worse additive drawdown. Append-only reviewed selections support rollback. Shadow output is hypothetical, not a live signal.

Render optional configuration: FAST_SCAN_ENABLED=false (set true to opt in); FAST_SCAN_5M_ENABLED=false (set true to collect 5m observations and require directional confirmation on supplemental alerts; the existing hourly policy remains unchanged). Supplemental GitHub Actions scheduled at :17/:32/:47 weekdays, shares primary workflow concurrency, with approximate New York scan windows and one claim per asset/resolution/quarter-hour. Atomic database claim limits supplemental attempts to 120 per UTC day, not entire account usage. No automatic retries. GitHub schedule delays, holidays, feed entitlements, Actions minutes and account traffic can affect latency/budget. Scanner fails closed; no alternate provider is configured. Twelve Data Basic publishes 8 credits/minute and 800/day, for internal usage; check actual quota and market data redistribution rights before enabling or offering public access (https://twelvedata.com/pricing). Actual futures feeds remain pending. 5m retention seven days; 15m retention 45 days.

Professional UI refresh: navy/blue palette, light mode retained, updated typography, navigation and terminal. Native SVG chart with completed stored 5m/15m/1h/4h/daily/weekly/monthly bars, candles/line/area, simple RSI, SMA20/EMA50, log scale, drag-pan, zoom buttons, keyboard shortcuts, crosshair/OHLC, horizontal/trend/Fibonacci drawings, entry/SL/TP overlays, expanded view and CSV/SVG export. No fabricated volume. Daily liquidity/structure overlays represent dated heuristic context, not orders. Drawings are local in-memory per chart view and reset on instrument/timeframe changes or reload. Chart reads refresh every minute; data is not a live tick feed. Chart interaction convention reference: https://www.tradingview.com/charting-library-docs/latest/getting_started/Shortcuts/. No proprietary library added.

New migrations applied with RLS and least privilege. Verify final CI, production browser rendering, opt-in scan and 5m entitlement, and new cohorts as history accumulates.

## TickerAll phases 19A–E (private demo, read-only)

Connect the account at https://tickerall.com/sign-up using an MT5 **investor** password, create a read-only TickerAll API key and copy the returned accountId. Render backend variables: TICKERALL_ENABLED=true, TICKERALL_API_KEY, TICKERALL_ACCOUNT_ID. Redeploy, go to /broker-terminal as administrator and click Test connection & discover symbols. Set TICKERALL_GOLD_SYMBOL and TICKERALL_NASDAQ_SYMBOL to exact discovered native names; redeploy. Then enable TICKERALL_HISTORY_ENABLED=true and TICKERALL_STREAM_ENABLED=true if permitted. Keep keys server-side. GET-only provider client checks exact account ID, MT5 and isDemo true; no password, session mutation or trade endpoint. Cold sessions must be re-warmed in the TickerAll dashboard. Symbol catalog is verified, but contract specs/instrument classification still require broker verification. Do not equate NAS100 CFDs with NQ futures or QQQ.

Admin terminal supports all nine native candle timeframes, current bid/ask/spread through authenticated two-second SSE snapshots from a single backend WebSocket subscription, live bid chart overlay, explicit freshness/error status and existing interactive chart tools. No tick-derived OHLC is written to history. No public feed redistribution. Stream reconnects with bounded exponential backoff and re-subscribes; free Render uptime and broker cooling are not guaranteed. REST download one bounded window per invocation, durable cursor/lease and exact account/symbol/timeframe namespace, strict UTC OHLC validation, partial/truncated coverage retained without advancing cursor, deadline windows shrink on retry. Broker history floor is not complete history. Default targets M1 7d/M5 30d/M15 180d/M30 90d/H1 365d/H4 730d/D1/W1/MN1 ~5y, subject to coverage and storage. Scheduled collection rotates one window/hour; manual recent/backfill available. Broker bar open timestamps are preserved; conservative close buffers on daily/coarser bars. Stored bars may be revised by provider; no vintage guarantee. No changes to existing market_prices/intraday_prices, AI training, Telegram signals, or orders. Phase 19F+ remains pending; live broker credential verification, real coverage/stream testing and data licensing review required. Official API https://tickerall.com/docs and terms https://tickerall.com/terms.


## Gold-only TickerAll phases 19F–H

TickerAll now exclusively maps TICKERALL_GOLD_SYMBOL (current broker XAUUSDm); TICKERALL_NASDAQ_SYMBOL is ignored. Nasdaq continues on the existing provider. /gold-lab is administrator-only and includes native Gold learning, historical/forward competition, a quote-gated ICT radar, virtual portfolio journal, and a read-only actual MT5 demo account/history snapshot. Native M15/H1/H4 observations remain separate. At least 1,200 M15 bars, 24 H1 and 12 H4 bars and aligned feature coverage are needed. 24 rule variants, chronological 70/30 diagnostics, six-epoch Q-learning, 320 strictly later M15 bars for prospective testing; retrain after 640 new bars. Recorded spread in price units when available plus conservative cost allowance; 5bps floor/fallback per turnover, no exact historical execution claim. No model is automatically promoted.

TICKERALL_LIVE_RESEARCH_ENABLED=false by default; true enables best-effort awake-process periodic narrow REST history refresh and private research/paper observation independent of the optional WebSocket. Requests stop at account verification if the session is cold. No webhook. The existing optional WebSocket subscription provides fresh bid/ask if available; without it completed-bar research is still visible but fresh quote-dependent signals and virtual execution abstain. TICKERALL_BROKER_ALERTS_ENABLED=false by default; true enables deduplicated outbound Telegram experimental setup and paper lifecycle messages, using the existing Telegram bot. No TickerAll webhook or Telegram webhook setup added; no paid service is automatically provisioned. Actual provider entitlements must be verified. No changes to existing production signal policy, no broker mutation endpoint, no execution key. Paper portfolio starts paused at virtual USD 10,000; administrator opt-in, one position, 0.5% planned risk, 10% allocation cap, 2% daily loss guard; units are hypothetical price units not verified MT5 contract lots. Samples every 10s while awake; gaps >45s pause and record coverage_unknown without fabricated P&L. Real demo account results are read-only and not assumed to be AI trades. Commission/swap reporting is incomplete per provider docs. Free hosting uptime/session reconnection remains deferred. See https://tickerall.com/docs for documented spread/history/stream/account contracts. 

### Consolidated navigation

Six primary workspaces replace the 24 individual research menu entries: Trading Terminal, Macro Research, ICT Workspace, Research Desk, AI Academy, Strategy & Replay. Notifications and Settings remain utility entries; AI Assistant is a Research Desk tab and Administration a Settings tab. Shared route-based tabs preserve all existing URLs, browser navigation, and each page's original data loading; there is no eager fetching of every module or removal of research functionality. Private MT5 Gold and admin pages remain access-controlled, with lock indicators. This is a navigation consolidation, not a merger of incompatible datasets or trading policies.


## Phases 15–18B: prioritized native history and experience replay

The existing hourly scheduled broker refresh now prioritizes M15/H1/H4 with rolling 45-day count targets of 1,200/300/75 respectively. An eight-hour cycle reserves recent refreshes for each native frame, three priority backfills, one short-gap repair, and one rotating secondary timeframe backfill. It does not increase the maximum scheduled candle-window requests per invocation (one); account and symbol checks remain mandatory. Actual counts, session availability, provider coverage and quota still determine progress. Backfill cursor and lease semantics remain unchanged; deadline windows shrink and later complete windows grow gradually within the original maximum. Explicit floor coverage stops a backfill without falsely advancing the cursor.

The private /broker-terminal can request one short native gap repair for M15/H1/H4. Scheduled repair is M15 only. It searches the most recent 600 stored bars, rotating among short same-day weekday UTC gaps, excluding overnight and weekend boundaries. This is a conservative heuristic, not a verified broker session calendar. Only returned, validated broker candles at exact expected interval opens can count as recovered; absent intervals remain unresolved. Repairs never move the durable historical cursor or synthesize prices. No alternative provider is mixed into native Gold observations.

New Gold learning cohorts include a fixed experience-replay challenger with a 512-transition buffer, 256 adverse-reward buffer and bounded six-epoch replay updates. Negative rewards are observations, not causal explanations. Development training uses only the historical training prefix; the frozen full-prefix challenger is tested on the same strictly later observations as the incumbent. Compare net reward, drawdown, sample/exposure requirements and gap exposure with the same cost model; no automatic promotion. Existing frozen artifacts remain unchanged, and old artifacts without a challenger remain readable. New metrics appear in /gold-lab when sufficient aligned coverage permits training. Historical diagnostics do not prove profitability. No new database migration, subscription, broker execution or Telegram policy change. Verify CI and production history/learning refresh before acceptance.


## Learned Gold signal validation

Native Gold radar now requires agreement from a frozen model that passed its strictly later forward research screen. Technical patterns remain visible even when the learned policy abstains. The virtual portfolio must be explicitly resumed; only prospectively recorded model-qualified virtual entries contribute to the pinned policy's accuracy evidence. Existing untagged outcomes do not count. Outcomes are committed with the paper state and journal in one compare-and-swap transaction. Target-before-stop with positive net P&L counts as success; stop, timeout, operator exit, unknown coverage and other outcomes count as failures. No fabricated fills or guarantees.

The outbound native Gold setup alert gate requires at least 100 terminal outcomes on at least 20 distinct UTC days, a descriptive Wilson 95% lower bound of at least 80%, no more than 5% unknown outcomes, and positive mean observed net R per attempted trade. The Wilson interval assumes independent Bernoulli samples; serial market dependence can weaken its interpretation. This is a conservative research screen, not a statistically assured live win rate. Unknown outcomes contribute no invented P&L; the unknown rate is separately limited. Entry alerts require an actual recorded virtual opening under the same policy and passing gate. Existing portfolio limits, fresh quotes and minimum net R:R still apply. Paper outcomes are sampled and cannot prove live broker execution accuracy.

New cohorts expose training input/weight fingerprints and actual nonzero parameters and replay-update counts; subsequent cohorts compare weight changes. Ongoing historical experience replay training is separate from frozen prospective validation. Actual paper loss reasons feed the evidence gate and are tracked; they do not yet directly retrain the Q weights. A paused, flat portfolio can retire its pinned policy only when a different forward-screened policy exists, preserving previous journal records and preventing reuse of retired policies. New model evidence starts from zero; maximum 64 deliberate retirements before an explicit future archival design is required. No automatic model promotion. Other macro/Nasdaq signal engines are not covered by this Gold-specific validation gate. No schema migration, new provider, new key, or broker execution.


## Production-only release and Gold feedback learning

Feature branches are tested through GitHub Actions; Vercel preview deployments are disabled at project level, and only a tested merge to main should trigger production deployment. Render remains main-only. Do not manually deploy previews.

New native Gold model cohorts freeze a bounded empirical feedback model trained on up to 500 completed, timestamped virtual journal events before freeze. Only policy-tagged, regime-tagged outcomes with known net P&L and risk enter training; unknown coverage and administrative exits remain in accuracy failure counts but do not teach market edge. At least 20 usable examples are required before offering a new feedback challenger; per strategy/direction/regime bucket requires eight examples. Scores use Beta(2,2) shrinkage and clipped realized net R; contexts with nonpositive mean net R or low observed success are avoided. Sparse contexts remain experimental. Scores are not calibrated probabilities, and observed selections introduce bias. The model learns an outcome-based filter, not a modification of historical Q weights. The historical forward test screens the base Q policy only; the composite feedback policy receives a new ID and must gather its own prospective evidence before alerts. Pinned old models remain unchanged until deliberate paused/flat rotation.

The entry alert gate now also needs the most recent 30 terminal outcomes to have at least 80% target success, no more than 5% unknown outcomes and positive observed net R. Existing policies without a rolling buffer collect new evidence first. No gate bypass, automatic model promotion, actual execution or promised 80–99% accuracy. The radar displays aligned normal/volatile, mixed and range regimes; no new signals are authorized in unaligned markets. No additional services or schema changes.


## Specialist committee and score reliability

New native Gold cohorts can train five separate empirical outcome models: direction, ICT pattern, execution R:R bucket, regime and combined strategy context. These are bounded, correlated specialists using the same observed journal, not independent external AI agents or measured institutional order flow. Up to 500 timestamped unique policy-tagged outcomes with entry R:R and regime are considered. The chronological 70/30 split requires at least 40 development and 20 scored holdout examples; entries overlapping the development outcome cutoff are excluded. Each specialist requires at least ten context observations and the committee requires at least three usable specialists. A frozen committee must beat the fixed 0.5 Brier baseline on its purged holdout. Strategy-specific negative mean observed net R vetoes its setup. Unknown outcomes are failures for target-success scoring, not invented P&L.

Composite specialist policies have distinct IDs, retain the base Q policy's forward screen, and require a new prospective sample with all existing accuracy and recent-performance gates plus at least 100 recorded entry scores and Brier below 0.25. The scores are empirical research scores, not guaranteed calibrated probabilities. Entry risk-reward must stay in the same specialist context bucket after actual sampled quote revalidation. Store predictions with the atomic paper journal; report Brier and reliability bins against realized target success. Existing pinned policies retain their definitions. No automatic promotion, schema changes, new credentials or broker execution.


## Proxy intraday signal evidence

New XAU/USD and Nasdaq QQQ proxy intraday cohorts freeze a target-success diagnostic for the selected ICT rule and learned Q direction agreement. It records one non-overlapping price-only attempt at a time: simulated entry, target reached with positive modeled net return, stops (including ambiguous stop-first), unfilled/invalidated attempts, timeout and unknown coverage. All attempted failures remain in the denominator; unknown fills/returns are never invented. The report includes Wilson lower bound, distinct days, known modeled net return and explicit sample limits. The existing 320-bar forward cohort is generally far too short to meet a 100-attempt/20-day gate; do not aggregate different policies or interpret the gate as a live certification. Longer fixed-policy prospective observation and integration with outbound NQ alerts are separate work. The Nasdaq Academy panel explicitly identifies the QQQ proxy. No native Nasdaq broker data, broker execution, live signal policy changes or schema migration.


## Synchronized native replay and portfolio diagnostics

The private broker research tools now load native M15/H1/H4 charts on one UTC cursor. Each frame excludes candles that close after that cursor, and stepping advances all frames together. This is causal historical replay of stored prices, not a guarantee of point-in-time vendor vintages. One on-demand request loads at most 160 bars per frame. The Gold Lab can request recent virtual portfolio diagnostics: marked equity only with a fresh sampled mark, planned entry risk and notional exposure, and remaining daily loss budget only for the current UTC budget day. A bounded recent journal report groups up to 200 terminal events by strategy and recorded regime, with known modeled P&L/mean R and target success counting unknown outcomes as failures. No actual broker risk, multi-instrument exposure, or missing P&L inference; existing risk limits and read-only execution remain unchanged. Both endpoints require administrator authorization and no-store responses.


## Native Nasdaq research, strategy evolution and provider resilience

Optional broker Nasdaq-index research requires TICKERALL_NASDAQ_RESEARCH_ENABLED=true and the exact verified TICKERALL_NASDAQ_SYMBOL, distinct from Gold. Leave disabled until broker instrument type, data rights, session and costs are verified; a broker index CFD is not necessarily exchange-traded NQ futures. The existing QQQ proxy stays separate. Native bar and model records are scoped by account dataset, exact symbol and separate model version; no Nasdaq alerts or orders. Collection alternates hourly slots between the configured instruments, and scheduled training alternates hourly as well. Native training shares a process-local lock to avoid simultaneous Gold/Nasdaq training. With both enabled, each receives fewer scheduled operations; manual refresh remains bounded. Existing spread/percentage-cost research assumptions are not broker-specific executable fees.

New native research cohorts compare the 24 predefined strategy variants over three disjoint development folds, preferring positive net performance in every fold, with at least three simulations per fold, at least twelve total, and no unresolved coverage. Selection uses only development observations. The chosen challenger is frozen for later historical holdout and independent forward assessment; no automatic production promotion. Existing models and evidence remain intact.

TickerAll GETs retry once on transport/5xx only, never on authentication or rate-limit failures. A failed or partial live history refresh blocks Gold radar entries for the rest of that 15-minute slot; the next slot may recover. Stored data remains available for clearly labeled research; no cross-provider candle substitution. A genuine second-provider failover, verified broker session calendar and native NQ futures identity still require operator-confirmed provider/instrument entitlements and metadata. No schema migration or new paid service.


## Security, resource control and separate policy alerts

Mutation bodies are limited to 256 KiB (32 KiB for Telegram webhook) with a 15-second total read timeout, including chunked bodies. Validation errors no longer echo submitted values. Admin Supabase token verification runs off the event loop. The process-local cache coalesces concurrent identical requests, bounds outstanding distinct work to 32, and prevents old in-flight results from repopulating an invalidated generation. Private operations status includes peak RSS and cumulative process CPU, not a continuous host-level benchmark. Shared public virtual portfolio aggregates history in pages and reports reserved entry notional per instrument, direction and pending/open state; this is not broker margin or current market exposure.

The existing Nasdaq price-first Telegram entry policy is withheld: independent QQQ research or broker-index evidence cannot certify that different policy. Other research and existing lifecycle observations continue. The native Gold prospective accuracy gate remains unchanged, and the separate spot Gold legacy research alerts are not covered by it. A matching long-duration prospective Nasdaq signal-policy ledger is still needed to resume Nasdaq entry alerts. Security regression tests do not replace dependency vulnerability scanning, live RLS/authorization verification, load tests or an end-to-end production audit.


## Long-duration Nasdaq policy validation and release audits

The hourly workflow records one non-overlapping, immutable attempt per observation date for the exact QQQ price-first hourly policy (not the Q/ICT challenger or the 5m supplemental alert). Evidence lives in the existing private price_learning_cohorts table under its own version. Only completed 15m bars strictly after freeze enter evaluation. Conservative worst allowed entry, no credit for an entry-bar target, stop-first, explicit unfilled/ambiguous/unknown/timeout failures, and 10 bps modeled round-trip costs; this is price-level research, not broker execution. Unknown returns are not fabricated. The gate uses the preceding 365 days, at least 100 resolved attempts and 20 distinct days, a descriptive Wilson lower bound >=80%, <=5% unknown outcomes, positive known modeled net R, and a recent 30-attempt deterioration guard. It must remain false until demonstrated; 80–99% is not a promise. Outbound delivery additionally requires NASDAQ_VALIDATED_ALERTS_ENABLED=true (default false), existing Telegram configuration, fresh signal and a newly committed attempt. Changes to the underlying policy, instrument, confirmation rules or cost assumptions require a new version and independent evidence. Existing QQQ diagnostic and native broker research remain separate. Read evidence under admin/Telegram; no new migration or provider key.

TICKERALL_SESSION_CALENDAR_JSON optionally accepts a reviewed source, reviewed_until (timezone-aware), and symbols mapping each exact broker symbol to sorted nonoverlapping [open, close] UTC windows. It restricts repair candidates to reviewed intervals, rejects expired or missing symbol entries, and does not assert independent verification of operator-supplied data. Without configuration, existing conservative heuristic remains; do not label broker sessions exchange-verified. Genuine second-provider failover requires matching instrument, time basis, licensing and adjusted-price conventions; no cross-provider substitute candles are introduced.

Dependency security audit runs on changes and weekly, separately from CI, using pinned pip-audit tooling and npm production dependency audit; findings remain visible as failures. Production safety smoke checks the deployed backend commit, private route 401/no-store responses, payload limits, validation redaction, and nine health requests in three bounded concurrent groups. It is not a capacity benchmark or authenticated end-to-end browser audit. Frontend deployment remains paused while GitHub builds validate source. On 2026-12-03 read-only production Supabase inspection confirmed RLS and restricted client privileges for the private learning/broker/journal/Telegram tables; ownership predicates exist for settings and notifications. Security advisor reported intentional no-policy service-only tables and disabled leaked-password protection; review feature availability before changing Auth settings.


## MarginPad NAS100 terminal (phases 20A–20I)

The private Trading Terminal has two distinct provider workspaces: Gold / TickerAll at /broker-terminal and Nasdaq index research / MarginPad at /nasdaq-terminal. The latter is the documented NAS100 index reference, not a verified CME NQ futures contract, and has its own SHA256 dataset namespace, exact symbol, candles and model versions. Existing QQQ analysis is labeled separate; no QQQ or TickerAll candle substitution. Selecting MarginPad disables legacy TickerAll Nasdaq collection/training and QQQ outbound alerts without deleting history. Gold's existing implementation is unchanged.

Configuration (server-side Render): MARGINPAD_ENABLED=true, MARGINPAD_NASDAQ_SYMBOL=NAS100, MARGINPAD_HISTORY_ENABLED=true, MARGINPAD_DERIVATIVES_ENABLED=true, MARGINPAD_REQUESTS_PER_MINUTE=12. Optional MARGINPAD_API_KEY for authenticated catalogue discovery. Default disabled for deployment safety; no key is required for the observed public historical endpoint. Fixed HTTPS host, GET-only, no trading endpoints. Public official documentation: https://marginpad.io/trading-api/ and https://marginpad.io/free-crypto-api/. Live contract tests returned NAS100 1,549 M15, 1,742 H1 and 1,166 H4 candles; older M15 page empty, market catalogue HTTP 401, NAS100 quote HTTP 409. Candle objects use Unix seconds, despite pagination end in milliseconds. Exact response identity is not independently proven for historical arrays; no executable quotes or guaranteed continuous futures sessions. Optional authenticated catalogue remains to be tested. Empty older pages are recorded as observed history boundaries, not a guarantee about the entire archive. Existing service-role-only database tables are reused, no new migration.

Hourly collection refreshes M15, alternating higher frames, with bounded backfill and manual short-gap repair. Immutable candle rows avoid revision-driven backtest leakage; no synthetic data or provider-volume conversion. Independent NAS100 multi-timeframe Q-learning, replay and strategy discovery require adequate contiguous M15 warmup and completed higher frames (higher-frame lookbacks can span index sessions). Frozen model evaluation remains separate. Long-duration research attempts pin the exact forward-screened model, count ambiguous/unfilled/unknown outcomes as failures, and expose the 100-outcome/20-day/80% Wilson/recent-positive evidence gate; outbound NAS100 alerts remain disabled. No guaranteed signal accuracy.

Five derivative panels: observed liquidations, open interest, funding, long/short positioning and estimated BTC liquidation levels. BTC data is explicitly cross-market context; an exact NAS100 liquidation row is separate if present. Crypto OI/funding returned empty during probe; never invent missing values or claim CME positioning. Daily immutable snapshots support five empirical context specialists and a one-step directional reward learner using later observed NAS100 closes, with chronological holdout, costs and learned-weight fingerprints. Context models are shadow research only, not merged into the main sequential Q state or prospective alert gate; free historical derivatives archive not available. Compare synchronized returns with Gold/QQQ descriptively, not as equivalent instruments. Bounded private data reads and admin-only endpoints. No new paid services, trades or actual broker execution.


## Phase 20J production readiness

The hourly MarginPad refresh bootstraps every missing learning timeframe, including H4, before routine alternating refreshes. Public historical data remains independent of optional account-key authentication: only the catalogue request sends the optional key. The private admin connection check and refresh-token-protected readiness check expose configuration booleans, catalogue verification, quote state, historical coverage and persisted-weight audit, never credentials. An HTTP 409 quote is explicitly unavailable; the last completed index close is labeled historical, not an executable price or interchangeable US100 quote. Funding and open interest can remain unavailable despite a successful transport response. The first daily derivatives snapshot is bootstrapped when absent. Frozen models are reread after insertion and weight fingerprints checked; nonzero weights establish learning activity, not validated profitability or accuracy.

Top-down stages now report sanitized per-stage errors, continue independent stages, skip macro-regime writes when required source refreshes fail, batch seasonality/bias/correlation/IPDA writes, and avoid nonfinite correlations. Production workflow logs only bounded readiness diagnostics and still fails on reported stage errors. The previous HTTP 502 root cause was not established by retained logs, so production refresh must be verified after release. No additional provider charges, orders, migrations or Vercel previews.


## Automatic terminal candles and shared research assistant

The private Gold and Nasdaq terminals now render MT5-style charts with a right-edge margin, OHLC crosshair, grid, candle bodies/wicks and optional forming candles. Gold provisional intraday M1/M5/M15/M30 candles aggregate actual TickerAll broker bid ticks received by the existing verified stream. NAS100 provisional candles aggregate bounded MarginPad REST price samples (nominal 15-second sampling while a chart is viewed), not an exchange tick stream. A forming candle opens at the first observation, not necessarily the true interval open; it is explicitly provisional, expires on stale observations/market closure/disconnect and never enters history storage, CSV exports or model training. Only provider-confirmed completed candles are used for learning. Higher timeframes use native completed observations rather than guessed session boundaries. CME NQ identity is not asserted.

Visible terminals poll stored history and quotes automatically; the backend coalesces chart demand by provider/timeframe, limits active refreshes and backs off on errors. Gold stream reconnects while its broker demo session is available; a cold TickerAll session still needs operator reconnection. Nasdaq uses REST, not a paid stream. The hourly GitHub workflow collects and persists training history even with no browser open, prioritizes missing Gold learning frames, and runs native collection/training before independent public data refreshes. Render free services can sleep and GitHub scheduled jobs can be delayed; no 24/7 tick-stream or exact historical archive guarantee. Other read-only dashboards refresh when visible; manual controls remain diagnostic fallbacks.

The website Research Assistant and private Telegram bot use the same OpenRouter engine, quota and price-first professional briefing prompt. Authenticated admins and the configured private Telegram destination may request scoped native provider/learning evidence; public chat cannot access private tools. The Telegram webhook validates its secret, private chat and sender, claims update IDs before AI calls, bounds conversation context and request frequency, and uses a bounded reply task after acknowledging the update. Conversation histories remain separate; private web chat is kept in session memory and Telegram context is bounded process-local memory. No raw prompts or responses are persisted in the Telegram delivery ledger. Plain text replies, structured alerts and lifecycle reports never execute orders. Use /ask <question>, plain text, /status, /signals, /bias, /performance, /clear and /help. The scheduled workflow checks the configured webhook and registers it if absent; never replaces a different webhook. The existing TELEGRAM_ALERTS_ENABLED, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_WEBHOOK_SECRET and OpenRouter settings are required. No new provider credentials or paid subscriptions. End-to-end Telegram delivery requires a real private message; successful webhook registration alone is not proof of assistant output.


## Evidence-based academy progression and native provider recovery

Intermarket now uses actual historical matched primary/peer dates with lagged peer observations, a frozen development policy and a purged later holdout. The daily SLV/SPY peer collector bootstraps historical observations where available. This is a historical capability exercise, not point-in-time live profitability proof. Existing frozen price-only experiments are preserved; Level 7 requires 20 costed development trades, Level 8 a positive frozen holdout, Level 9 independent sequential post-freeze evidence, and Level 10 at least 60 non-overlapping primary forward windows, positive review-required evidence, earlier gates and a recorded administrator review. No manual unlock or invented outcomes.

TickerAll: to automatically rewarm an existing verified MT5 demo account, set TICKERALL_AUTO_RECONNECT_ENABLED=true and TICKERALL_DEMO_INVESTOR_PASSWORD to the **demo investor/read-only password**, only in Render backend secrets. Existing API key, account ID and Gold mapping remain unchanged. Uses documented POST /v1/accounts/:id/reconnect, validates the roster before and after, serializes attempts and backs off after errors. No trading endpoint, paid plan or account creation. Without a valid password or provider acceptance, reconnect remains blocked. Free hosting does not provide continuous uptime.

NAS100 paper laboratory: separate prospective journal, at most one attempt per UTC date, model ID attached, conservative completed-bar outcome evaluator, 0.5% planned loss and 10% notional cap, halt on unknown coverage or 10% modeled drawdown. Gap loss can exceed planned risk; the journal reports known simulated P&L only. Radar is research-only. Historical replay uses selected completed prefix, not future-trained weights. Price acceptance is candle-range intersections, not traded volume. Symmetric hypothetical shock scenarios and session/robustness summaries do not forecast releases. Context-augmented sequential challenger uses actually observed derivatives snapshots, causal alignment, TD-priority and regime-stratified historical replay, frozen development weights, separate price-only comparator and later forward evaluation. Minimum 30 aligned development days and 200 aligned steps. No automatic promotion; insufficient data stays collecting. Regime replay mitigates rather than proves elimination of forgetting.

Optional MARGINPAD_VALIDATED_ALERTS_ENABLED=false (default): exact frozen prospective model evidence, current sampled reference price, net reward/risk and listed high-impact calendar day checks must all pass before a new notification; no broker orders. Calendar is date-only and incomplete; new native Gold alerts are also withheld on listed high-impact release dates or unavailable calendar. Existing lifecycle reporting continues. Verified CME NQ data, equivalent-instrument failover, exchange volume, complete session calendars, authenticated browser tests, comprehensive load testing and backup/restore rehearsal are external or further operational prerequisites. No new paid services.

Operational recovery: use the Supabase dashboard to check available database backup options for the actual plan. Before destructive schema changes, create an encrypted off-site logical database dump using the approved direct/pooler connection from an operator-controlled machine and retain it outside GitHub. Verify restoration to an isolated disposable database before relying on it. Never put database passwords, dumps or broker credentials into a repository or Actions logs. Existing tables are reused by this release, with no schema changes.

## NAS100 causal context and alert deterioration guard
Context specialist v2 accepts only observed inputs with provider timestamps no later than their immutable collection freeze and at most one hour old. Untimestamped and future observations are excluded, not imputed; previous v1 artifacts are unchanged. This does not create historical derivatives data or change the separate sequential challenger. NAS100 prospective validation additionally suspends outbound eligibility when the latest 30 resolved same-policy attempts are insufficient, older than 14 days at the most recent attempt, below 80% target success, have more than one unknown, have nonpositive known net R, invalid results or a peak-to-trough loss of at least 10 modeled R. The existing 100-attempt Wilson gate remains required. Diagnostics include reason counts, recent target rate, net and drawdown. These conservative research limits are fixed, not optimized from the holdout. No calibrated per-signal probability exists until independently frozen probability forecasts mature; empirical target rates are not that probability. No execution, new secrets, migrations or paid services.


## Native intraday Academy and chart workspace

The daily institutional Academy is unchanged. Separate administrator-only MT5 Gold and MarginPad NAS100 research cards show Level 9 and Level 10 progress. Level 9 requires the existing frozen sequential evaluation of 320 post-freeze M15 candles, at least 100 valid and 30 exposed steps, positive net performance versus the baseline, no gap exposure, and acceptable drawdown. Level 10 reserves that entire first sample, then uses 60 later disjoint 17-bar windows (16 modeled decision steps each), positive candidate return, positive block-resampled lower difference, at least 480 valid and 60 exposed steps, and drawdown no worse than baseline. Discontinuous windows are excluded and counted. All observed window prefixes must remain unchanged; provider revisions block evaluation rather than silently rewriting history. The reference is chronologically pinned; a failed cohort may be followed by a later independently frozen cohort. Incumbent and experience-replay challenger diagnostics are visible; no automatic promotion. Explicit independent review binds the reference ID and evidence hash. These native research gates do not override the daily Academy or signal-release rules. At least 1,340 post-freeze M15 observations are needed without gaps; more may be needed in practice. No new credentials or schema changes.

The shared SVG price chart now has TradingView-inspired dark grid styling, OHLC bars, Heikin Ashi display, EMA 200, Bollinger Bands and ATR, horizontal ray and vertical markers, trend and Fibonacci tools, rectangle and measurement tools, three-click entry/stop/target position planner, OHLC snap, hide/undo/clear, per-instrument/timeframe local drawing persistence, focus-wheel zoom, price-axis dragging and auto-scale. Raw provider candles remain the source for CSV exports and training. Heikin Ashi is synthetic display only; provisional sampled candles remain excluded from training. Drawing geometry and risk/reward are illustrative, not broker orders. No proprietary TradingView library or paid subscription.

## Bounded macro refresh and native learning retention
The scheduled workflow refreshes each of the 15 allowlisted official macro series independently and retries a failed series once. The same protected endpoint accepts an optional series query; unknown series are rejected, failures remain visible, and deterministic upserts do not duplicate observations. Storage runs off the async event loop. This mitigates the observed HTTP 520 on the prior long aggregate request; the original root cause was not proven. No substitution or fabricated macro values.
Gold and NAS100 later native cohorts may freeze a separate warm-start challenger when at least 100 valid contiguous transitions follow the prior training cutoff. Prior weights are immutable, unvisited cells preserved exactly, updates anchored to old weights, and up to 128 adverse observed transitions rehearsed. Failure reason counts and weight hashes are recorded; equal future data and costs compare challenger with incumbent. A review-only result is not proof of retention of market edge; no automatic trading-policy promotion. Existing cohorts and validation policies are unchanged.
NAS100 fixed-policy prospective attempts may freeze a Beta(2,2)-smoothed target success estimate once 30 earlier same-policy outcomes have actually been resolved. Score only subsequent matured, frozen forecasts; report Brier score and reliability bins, 100 scored forecasts required before review. This is a base-rate research forecast, not individualized calibrated confidence or guaranteed success. Unknown/unfilled count as non-target wins; no backfilled predictions or changed alert eligibility.
NAS100 hypothetical paper sizing now reduces risk from its existing 0.5% ceiling at 2.5% and 5% drawdown and halves the budget during high observed volatility. The 10% notional cap and 10% drawdown halt remain; new sizing policy is recorded on each attempt, prior attempts unchanged. No real execution, extra keys, paid services or migrations.

Native adaptive-exit challenger uses completed contiguous 14-period true range, structural invalidation, at most twice the structural distance and a mapped liquidity target cap. A conservative cost-floor reward/risk requirement causes abstention when the available target is too close. The chosen development strategy is unchanged; a separately labeled variant is compared on historical holdout and later forward observations using the existing conservative simulation. Ten resolved trades on each side, no unresolved outcomes and positive relative net performance are required for review only; never change validated alerts or claim optimized live execution. Actual spread can reduce net reward/risk.

## Provider reliability and reviewed session calendars (25A/B/E/F)

TickerAll recovery retains the original sanitized reconnect failure across cooldown checks, distinguishes credential rejection, access rejection, unavailable reconnect endpoint, provider rate limits and broker reachability, and rechecks the exact demo MT5 roster before any reconnect. One POST per attempt; subsequent read-only confirmation polls, bounded exponential backoff and shared collector cooldown. The first scheduled recovery catch-up prioritizes M15. A manually reheated session resets recovery after a fresh roster check. Rate-limit cooldowns honor numeric Retry-After within a 60–3600 second safety bound. Recovery state is process-local (free-host restarts reset it); sanitized original failures are logged. No paid always-hot feature or credential changes. If credential/access rejection persists, verify the existing read-only demo password/key in Render and reconnect that same account via the provider dashboard. Reference: https://tickerall.com/docs and https://tickerall.com/faq.

MarginPad respects provider 429 cooldowns across read callers and bounded transient retry. Exact broker and index identity remains separate; NAS100 is not CME NQ, QQQ, US100 or a substitute for the broker Gold CFD. Both terminals expose last completed same-dataset M15 reference with age, explicitly non-live and non-executable. No cached price can authorize a signal, and no independent equivalent feed is verified or enabled. MarginPad index market-hours behavior: https://marginpad.io/index-trading-simulator/.

Optional `TICKERALL_SESSION_CALENDAR_JSON` and `MARGINPAD_SESSION_CALENDAR_JSON` accept operator-reviewed, provider-specific exact UTC windows (no auto-inferred holidays). Format: `{"provider":"tickerall","source":"operator reviewed exact broker schedule","reviewed_from":"<UTC ISO time>","reviewed_until":"<UTC ISO time>","symbols":{"<exact broker symbol>":[["<UTC open>","<UTC close>"]]}}`. Use `marginpad` and `NAS100` for the separate index document. Only reviewed windows and explicit coverage bounds may establish a scheduled closure; old documents without reviewed_from still support positive windows but cannot establish closure. Invalid or expired configured calendars block new native alerts/setup attempts until reviewed; absent documents remain unknown and existing fresh-data/evidence gates apply. Gap repair only treats short discontinuities within a reviewed continuous session as candidates when a reviewed calendar is present; no synthetic candles. Calendar configuration does not independently verify broker or provider hours; obtain exact source calendars including holidays, early closes and DST before populating either setting. Existing lifecycle management continues. No schema migrations or new paid dependencies.

## 25E/F follow-up: redundant transport and session evidence
When the Gold chart is actively viewed and the broker WebSocket does not supply a fresh tick, the same verified hot MT5 demo account may provide an exact-symbol REST bid/ask reference at most once per minute, subject to provider cooldown. The documented TickerAll quote response has no tick timestamp (https://tickerall.com/docs); receipt time is not market time. It is displayed separately, expires after two minutes, and cannot form candles, feed training, qualify an alert or execute a trade. No reconnect mutation is made by the backup probe. This is same-provider transport continuity, NOT independent provider redundancy. Independent failover is still blocked until exact instrument/source identity and live overlap are established; a differently priced CFD, ETF or futures contract is not a substitute.
Both native terminal status views distinguish observed current session evidence from reviewed schedule. A fresh timestamped Gold broker tick or recent MarginPad quote can be reported, and a symbol-specific MarginPad market_closed response is closure evidence for up to three minutes from receipt only. Unavailable/aged quotes are unknown rather than closure. Conflicts with configured hours are displayed; future sessions are never inferred from observations. MarginPad documents market-hours behavior but not a complete symbol-specific holiday schedule (https://marginpad.io/index-trading-simulator/). Admin POST /api/broker-data/admin/calendar-review accepts provider, exact configured symbol, and document (JSON string); checks format and explicit review coverage without saving, verifying authenticity or changing configuration. Actual provider schedules with holiday and early-close exceptions must be obtained and reviewed before setting the existing calendar environment variables. No schema, credential, paid service or signal gate changes.


## Broker session recovery and provider evidence
Keep the MT5 investor password in Render's server-side secret environment, not GitHub, the browser, or logs. For the documented POST /v1/sessions recovery path, set TICKERALL_DEMO_LOGIN (numeric broker login) and TICKERALL_DEMO_SERVER (exact server) alongside the existing TICKERALL_ACCOUNT_ID and TICKERALL_DEMO_INVESTOR_PASSWORD. Use a TickerAll investor-only API key with access to that existing demo account. Without both additional values the existing account reconnect route is used; mismatched or incomplete settings stop recovery. A returned account ID must match the configured demo before data collection resumes. No automatic fallback after access rejection, no order calls, and no paid password storage. Rotate/delete secrets in Render. A failed provider recovery remains a failed scheduled refresh, but independent modules continue. A configured Telegram destination receives a daily deduplicated operator-action notice. Admin-only /api/broker-data/admin/provider-quality audits completed bars and reviewed session gaps independently; it does not verify a second provider or CME NQ. Gold model persistence is hash checked like MarginPad. Actual broker connectivity and prospective model results still require operational evidence.


## Private operator controls and evidence safety
The broker terminal can check the verified demo roster without reconnecting, explicitly request server-side recovery (existing opt-in and cooldowns still apply), and inspect stored provider-quality diagnostics. Broker credentials remain Render environment secrets; no browser credential submission or new storage schema. The audit also shows the existing Twelve Data completed daily XAU/USD close as a separately labeled display-only independent reference. It is not an equivalent MT5 session, executable quote, or training replacement. Native Gold policy selection and NAS100 attempt generation reject absent or mismatched persisted Q hashes. Gold alert evidence also expires after 14 calendar days without a completed outcome; paper research may continue to collect evidence, but no automatic promotion or switch to an unvalidated replacement is permitted. Genuine CME NQ entitlement, volume/open interest, independent equivalent live Gold and prospective performance remain external gates.


## Bundles 1–5: operational recovery and research safeguards
- Startup recovery runs once when history collection and explicit reconnect consent are enabled and neither existing live collector is active. A confirmed operator-reviewed market closure blocks reconnect writes; unknown holidays are not inferred. Provider cooldown is respected. Credentials remain in Render's secret manager, linked from the private terminal. No browser-based secret persistence or broad Render API token is introduced.
- Nasdaq terminal adds separate, on-demand official CFTC Legacy Futures Only weekly NQ (209742) and MNQ (209747) positioning/open-interest history. This is delayed regulatory context, not live CME OHLC, intraday volume, or a replacement for MarginPad index candles. No trading or model input uses it. Paid data entitlements remain external.
- TICKERALL_AUTO_POLICY_ROLLBACK_ENABLED=false by default. Gold policy rotation archives up to four independently eligible policy-specific evidence snapshots. Opt-in rollback considers only a fresh, integrity-verified archive after current mature evidence fails, never while virtual exposure is open. Restored policy remains paused for admin review; no automatic promotion, no transfer of outcomes between models. Historic retired summaries without full evidence cannot be restored. NAS100 policy rollback remains separate work.
- Gold outbound gating now additionally rejects recent 10R drawdown and rechecks current durable policy evidence and pause state after asynchronous news checks. Virtual Gold risk halves in volatile conditions or at 5% known equity drawdown, compounds reductions, and halts new entries at 10%. Legacy accounts without a stored peak begin with the greater of current equity and the initial virtual balance. None of these safeguards establishes 80–99% accuracy.
- Production safety smoke runs after main backend changes, tests unauthenticated private routes, invalid tokens, input limits, no-store headers and bounded health concurrency. No live orders or preview deployment.

### Recovery drill (operator-run, isolated target)
Before enabling a credential vault or changing schema, export a logical database backup through an authorized Postgres connection to encrypted operator-owned storage. Use pg_dump --format=custom --no-owner --no-acl for the application schema, separately record migration versions, and keep configuration secrets in the approved secret manager, not the dump or GitHub. Verify the archive with pg_restore --list and SHA-256; restore only into a disposable, isolated database with no production keys, endpoints, scheduled jobs or Telegram credentials. Compare table counts, model hashes, RLS and role grants with a read-only source manifest, and run the application test suite against isolated fixtures. A dump listing or hash is not proof of successful restoration. Never run pg_restore --clean against production. Supabase Auth, Storage and secrets need their own recovery procedure. Production restore has not been exercised without an isolated target and backup. Review Supabase Auth leaked-password protection separately; the existing signup UI check is not a server-side substitute.


## Regime strategy refinement, signal intelligence and learning progress
- Native Gold and MarginPad NAS100 separately select a fixed ICT rule for each aligned normal/high-volatility context using three chronological development folds, freeze the rule map and SHA-256 fingerprint, and compare against the same-regime incumbent on the untouched later forward window. The ordinary holdout remains a diagnostic, not a selection input. The challenger is research-only, never automatically promoted; a weak or sparse regime receives no rule. Existing frozen cohorts are not rewritten; the next eligible native retraining produces this artifact.
- Prospective outcomes are tagged with their entry-time volatility regime. Gold aggregates its own exact policy outcomes in atomic paper state; NAS100 uses prior resolved tagged rows of its pinned policy from the existing bounded ledger. Existing untagged outcomes are not retrospectively classified. Outbound alerts now require the existing global evidence gate AND a context gate (20 tagged outcomes, 95% Wilson lower bound at least 0.60, positive known net R, at most 5% unknowns, latest evidence within 14 days). This context filter never reverses direction or replaces the global 0.80 lower-bound gate. Research attempts continue without outbound eligibility. These fixed research thresholds are conservative choices, not demonstrated optimal thresholds.
- Private Gold lab and NAS100 terminal display bounded persisted training fingerprints, replay updates, nonzero weights, retained cells, forward evidence, regime challengers, observed target rates, unknown outcomes, loss reasons and calibration samples. Reports disclose no raw weights or credentials. Existing NAS100 artifacts without weight-change metadata display unavailable until subsequent retraining. No new migrations, paid services, or preview deployments.


## Native chart workstation
The shared PriceChart now uses the installed Apache-2.0 TradingView Lightweight Charts 5.x engine, with attribution enabled, on the existing source-specific provider bars. Native time/price scaling, wheel/pinch navigation, draggable pane scales, seven chart display modes, twelve configurable study types (MACD fixed 12/26/9), nineteen drawing types, editable anchor relocation, object list, lock/duplicate/delete, undo/redo, local settings, PNG snapshot, CSV export and historical bar replay. ICT arrays, liquidity, structure and entry/SL/TP stay on the native chart; replay excludes current AI overlays and live quotes. Historical replay uses the available loaded window, not exchange tick replay. The client performs studies on raw OHLC and does not insert chart outputs into training data. Real volume, footprint, order flow, VWAP and volume profile require verified volume; they are not fabricated. Drawing edits are click-to-relocate, not drag handles. Local browser storage is not account-synced. TradingView proprietary Advanced Charts, Trading Platform, Pine Script, community studies, complete drawing catalog, alerts, synchronized multi-chart layouts and order execution are not included. Advanced Charts licensing and private use require vendor approval; do not copy proprietary assets or scrape TradingView. No new dependencies or backend changes.


## Final bundles 32–34: independent policy governance, recovery and chart tools
- NAS100 same-policy contextual Beta forecast conditions only on prior resolved direction and volatility regime, with 20 minimum training attempts and matched prequential Brier comparison against the existing base-rate forecast. Review only after 100 matched forecast outcomes. No guaranteed accuracy.
- Optional MARGINPAD_AUTONOMOUS_POLICY_ENABLED=false by default. When enabled, one independently forward-screened, hash-verified shadow policy collects its own attempts without notifications. No rotation for an immature incumbent or pending outcomes; a mature failing incumbent may switch only to a separately qualified policy meeting its own overall and both regime gates, or roll back to a qualified prior policy. Decision pointer is persisted by compare-and-set in a reserved broker_learning_cohorts namespace. Disabling automation preserves the existing persisted active pointer. Gold automatic promotion is not included. All signals remain research only and use existing evidence/news/quote controls. No results are transferred between models.
- Optional TICKERALL_DURABLE_RECOVERY_ENABLED=false by default. The existing service-role-only cohort table stores a dedicated scoped reconnect lease before any reconnect POST. Active lease blocks another cold-account write after restart; database failures fail closed when enabled. Existing Render investor password remains server-held, no new credentials, no in-app secret vault. Scope depends on configured dataset and first configured instrument; do not change identity during recovery. Test lease and schema with isolated credentials before enabling.
- Scheduled provider health snapshots are bounded to 24 UTC hourly samples per day, reported for the last 30 days at admin /api/broker-data/admin/provider-health?provider=tickerall or marginpad. Samples are not continuous uptime. No raw provider payload or credentials stored. Date-matched Gold spot vs completed broker daily discrepancy is display-only; 0.5% review threshold, no matching close-time proof, no live failover.
- Chart select mode now supports dragging an unlocked anchor; pointer cancellation restores prior geometry and a completed gesture is a single undo. Added Fibonacci fan/channel and anchor-defined Gann fan. Existing one-shot placement stays the default. Actual browser interaction still requires acceptance tests.
- Remaining dependencies: verified equivalent live Gold and licensed CME NQ/MNQ feed, verified calendars, encrypted admin credential vault, true tick-based synthetic charts, complete wave/drawing catalog, account-synced templates and chart alerts. No schema migrations or paid services are introduced.

- Institutional terminal has an optional linked Gold and QQQ-proxy chart comparison, independent scales and gesture-linked time ranges, disabled in replay. Native provider terminals retain their source identity. Provider reliability and model lifecycle diagnostics are visible in the private terminal panels.
- Gold and NAS100 freeze a one- or two-completed-bar delay challenger only when all three development folds beat the next-open baseline, then compare without reselection on holdout and forward observations; pre-entry touch of either stop or target invalidates the setup. This is research, not an execution policy. Admin cross-asset confirmation endpoint uses exact overlapping completed native M15 returns for descriptive correlation; no live confirmation claim or signal gate. 


## Chart research completion and reconnect diagnostics
- Preserve the actual broker reconnect rejection in scheduled error reports. TickerAll still rejects the current credentials/access path; verify exact read-only demo login and broker server plus API key scope. Do not mark a provider authorization failure as success, bypass investor-only restrictions, or fabricate live candles.
- Native chart adds editable MACD lengths, source selection, Bollinger deviation, custom restricted SMA/EMA/ROC formula grammar with optional scalar and offset (no arbitrary code execution), manual Elliott ABC and impulse labels, Gann box, customizable Fibonacci/Gann ratios, fill opacity and labels. All tools retain one-shot placement by default.
- Local one-shot price crossing alerts compare the latest observed completed bar with the last recorded observation; no server notifications, missed-bar reconstruction or real orders. They may detect a crossing across an observation gap, not its exact time. Replay does not advance alerts. Close-only Renko/Range/Kagi/Point & Figure research previews aggregate movement per bar, not true tick-based synthetic charts.
- Account template slots require the additive chart_templates migration; 24 slots per account, owner-only RLS, no anonymous access or unnecessary service role grant, explicit save/restore and delete, source/timeframe matching, size bounds and sanitized fields. No broker secrets are uploaded. CI tests ownership on a disposable PostgreSQL database. Production migration and authenticated UI acceptance must be verified separately.
- Remaining: genuine live alternate Gold, licensed CME NQ/MNQ and verified traded volume/tick history, broker login authorization and reviewed calendars, isolated credential vault security and Gold autonomous promotion with independent prospective evidence. No exact TradingView/Pine parity is claimed.


## Assistant and Telegram research upgrades
- Private Telegram command center (/menu) uses authorized inline callbacks with a fixed read-only command allowlist. Existing webhook URL and secret are retained; scheduled registration adds callback_query only for the expected URL. All command mutations are deduplicated. /gold, /nasdaq, /chart, /liquidity, /learning, /setups, /sessions, /calendar, /risk, /manage, /review, /agents, /journal, /alerts, /settings and personal preference commands are available. /chart renders a bounded PNG of actual stored completed native M15 candles, not synthetic AI prices.
- Account assistant workspace: explicit 24-slot conversation library, title search, save/rename/load/delete, fullscreen, report export, quick vs research mode, source-linked native evidence cards and internal quota reservations. Signed-in browser sessions no longer share the public conversation scope. New owner-only assistant_conversations table; telegram_research_state is service-role only. Telegram memory is off unless /memory on, and /clear clears persisted history; /memory off removes it. Telegram and website history are deliberately separate; secure account linking remains to be built.
- Administrator-only chart screenshot analysis accepts one PNG/JPEG <=1 MB with user consent and sends it only to the configured free NVIDIA Nemotron Super VL model; shared quota enforced, no image persisted by Macro and no arbitrary remote URLs. Free provider support must be confirmed in production. No voice pipeline or streaming is claimed.
- Simulated risk sizing requires explicit currency-per-price-unit multiplier. /manage evaluates arithmetic partial exit/break-even scenarios only. /review shows bounded virtual ledger and recent outcome reasons, /journal holds 40 self-reported notes, /forgetjournal confirm clears them. No execution or automatic stop amendments.
- Native analyst desk provides M15/H1/H4 completed-bar context, validation, scenarios and counter-evidence. /agents returns ten deterministic specialist roles using existing persisted evidence; not ten independently running LLM agents.
- TELEGRAM_PERSONAL_RESEARCH_ENABLED=false by default. After migration and testing, enable it on Render to run the existing scheduled workflow's personal refresh endpoint. /alert gold above 3000 (example only), /unalert ID, /alerts; up to 20 one-shot rules, only adjacent completed M15 closes within 45 minutes and after creation. Missed gaps are not reconstructed. Delivery uncertainty is surfaced instead of auto-retrying duplicates. /watch gold|nasdaq|both, /quiet 22 6 (UTC), /briefings on, /eventreminders on, /marketwatch on are opt-in. Fixed UTC briefing windows are not verified trading session hours; calendar reminder uses dates only; structure/sweep observations are heuristic, not validated trade signals. Quiet hours only govern new personal research notifications, not legacy signal reports.
- Migration 20261206064500_assistant_workspace.sql must be applied independently after disposable PostgreSQL RLS tests. No additional paid dependencies. Voice, secure cross-channel account linking, actual streaming, automatic strategy backtesting and mentorship progression, trailing-stop research, comprehensive journal analytics, true autonomous agents, richer scheduled cross-asset/model-change notifications and authenticated end-to-end acceptance remain outstanding.


## Advanced assistant capabilities
- Telegram voice uses the fixed free OpenRouter Fish Audio Transcribe 2 Pro and S2.1 Pro Free model IDs. Requires TELEGRAM_VOICE_ENABLED=true and /voice on; Ogg/Opus <=45 seconds and 1 MB. Audio is downloaded only from Telegram's fixed file host and never persisted locally; it is sent to the transcription provider, and an optional configured TELEGRAM_TTS_VOICE ID sends an MP3 summary via sendVoice. Text response precedes speech; provider failure leaves text available. Shared quota includes transcription and speech requests. Verify free provider format/voice support before enabling.
- Administrator-only Telegram shared thread: create code in assistant workspace; send /link CODE in the configured private chat within five minutes. One-use high-entropy hashed challenge, verified server-managed admin identity, explicit pull/push latest 12 messages, revision conflict detection, no credential exposure. Pairing clears prior bot memory and enables memory. /unlink or website unlink clears shared history; account library copies remain separate. Sync is explicit, not background auto-merging.
- Native OpenRouter streaming parses real SSE deltas and reconstructs bounded tool calls; the web client receives NDJSON events, labels provisional text as draft, resets it when tool calls occur and persists only complete responses. Toggle streaming off for standard request fallback. Provider support and real browser streaming require acceptance checks.
- /backtest gold|nasdaq and private AI strategy-comparison tool run fixed historical native strategies and optional three-bar trailing stops activated only after a +1R close, effective next bar. Same bounded observations and costs, stop-first ambiguity, gaps unresolved; no historical winner promotion.
- /mentor, /quiz A|B, /mistake TAG NOTE, /mentor progress, /forgetmentor confirm provide five introductory educational lessons and bounded voluntarily tagged self-reports. No psychological diagnosis or inferred real-trade outcomes.
- /autonomy on plus TELEGRAM_PERSONAL_RESEARCH_ENABLED=true and TELEGRAM_AUTONOMOUS_RESEARCH_ENABLED=true opts into two separate bounded, read-only LLM analyst roles (quant and risk), max one each per weekday UTC morning. Durable claim precedes requests, existing shared quota, no tools or external actions. This extends rather than replaces the ten deterministic specialist views. /diagnostics on adds policy/gate-change observations and recent three-matched-M15-return divergence warnings; no predictive claim or automated execution. Existing quiet hours apply.
- Production safety smoke checks new admin endpoints without credentials. Manual Authenticated assistant acceptance workflow requires short-lived test administrator and ordinary-user access tokens in GitHub Actions secrets ASSISTANT_SMOKE_ACCESS_TOKEN and ASSISTANT_SMOKE_MEMBER_TOKEN; it never prints private responses, sends Telegram messages, calls AI or changes accounts. Delete temporary secrets after the test. Without these tokens, actual authenticated production testing remains outstanding. No additional schema or paid services.


## Website voice conversations
- The signed-in administrator assistant includes microphone conversation controls. Press Speak and explicitly consent before recording. Browser MediaRecorder sends bounded Ogg/Opus or WebM audio to the existing free Fish Audio transcription model via authenticated server endpoint. Up to 20 seconds and 240 KB per recording; best-effort silence detection, manual send and hard timeout. No raw audio stored by Macro. Browser microphone permission and supported codecs required.
- Completed transcriptions become normal assistant questions using selected research/stream mode and existing chat history. The full response remains visible. Device playback uses browser-reported local speech voices; Auto falls back to the configured Fish Audio free TTS (max 1,000 text characters), or explicitly choose either mode. Cloud speech uses TELEGRAM_TTS_VOICE if configured; no model name or new API key is required. All provider requests use the existing shared quota. Free model availability and audio format support are not guaranteed.
- Hands-free mode is explicitly opt-in, limited to five turn-taking exchanges. Mic releases before transcription and playback, reopens only after successful playback, stops on hidden page, account change, cancellation, error, or quota limit. It is not simultaneous full-duplex real-time voice. Read last answer checks the current authenticated thread.
- Existing Telegram voice behavior is preserved using shared transcription/speech helpers. Voice APIs enforce admin auth, fixed model identifiers, request rate/size limits, and no-store responses. No schema changes or extra paid services. Actual device microphone/speaker permission, codec, audio provider and browser playback acceptance remain to be tested on production.
