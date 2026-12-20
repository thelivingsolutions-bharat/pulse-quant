# Pulse Quant

Professional personal Indian-market trading scanner, Telegram alert bot, Supabase persistence layer, and live desk dashboard.

Pulse Quant watches:

- **Nifty 50 & Sensex options** — spot, option-chain walls, PCR, max pain, IV, and high-probability CE/PE strike selection
- **Intraday moving stocks** — Nifty 50 constituents and liquid F&O movers versus Nifty and the parent sector
- **MCX Crude Oil** — session-aware intraday setups with inventory/macro gating
- **Next-day / pre-market trading plan** — FII/DII flows, option positioning, bulk/block deals, and Highly Bullish / Bullish conviction tiers for tomorrow

Heavy scanning runs on the backend. The browser is a live awareness desk, not the compute engine.

The stack ships with a realistic **demo/simulation provider**, so the scanner, API, and dashboard work before Upstox, Supabase, or Telegram keys are added.

## Layout

```
backend/                 FastAPI scanner, indicators, providers, alerts
frontend/                Institutional dark-mode desk UI
supabase/migrations/     SQL schema for snapshots, walls, signals, journal, fundamentals, events, trading plans
.env.example             Required environment variables (never commit secrets)
```

## Quick start (demo mode)

```bash
cp .env.example .env

# Backend
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Frontend (second terminal)
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). The API health check is [http://localhost:8000/api/health](http://localhost:8000/api/health).

With no Upstox key, the scanner stays on simulated NSE/BSE/MCX data. Setting only `UPSTOX_API_KEY` switches the desk to live mode and sends that key as the Bearer credential. On weekends and after the cash close, the client loads the last completed session's daily and 15-minute candles, closing spot, PDH/PDL/PDC, and option-chain walls, and the status badge reads `Live (EOD / Market Closed)`. `/api/health` and the dashboard status pill report whether live quotes succeeded or fell back to demo, without exposing the key.

### Single-process production serve

```bash
python3 build.py
PORT=8000 python3 -m uvicorn server:app --host 0.0.0.0 --port 8000
```

Open [http://localhost:8000](http://localhost:8000). The built desk, `/api/*`, and `/ws/live` are served from that one origin. Leave `VITE_API_BASE_URL` and `VITE_WS_URL` blank so the browser never calls `localhost:8000` after publish.

## Tests and production build

```bash
cd backend
pytest -q

cd ../frontend
npm run build
```

## Upstox API

1. Create an app at [Upstox Developer](https://account.upstox.com/developer/apps).
2. Complete the OAuth login and copy a valid access token.
3. Set these in `.env`:

```
DEMO_MODE=false
UPSTOX_API_KEY=...
UPSTOX_API_SECRET=...
UPSTOX_ACCESS_TOKEN=...
UPSTOX_REDIRECT_URI=http://localhost:8000/api/upstox/callback
```

The client uses Upstox REST v2 for quotes, historical/intraday candles, and option chain/greeks. It rate-limits requests, retries HTTP 429, and falls back to demo data if the token is missing or rejected.

Index keys used by the client:

| Symbol | Instrument key |
| --- | --- |
| Nifty 50 | `NSE_INDEX\|Nifty 50` |
| Bank Nifty | `NSE_INDEX\|Nifty Bank` |
| Sensex | `BSE_INDEX\|SENSEX` |
| India VIX | `NSE_INDEX\|India VIX` |
| MCX Crude | `MCX_FO\|CRUDEOIL` |

Equity keys follow `NSE_EQ|<SYMBOL>`. Refresh the access token daily; Upstox tokens expire.

## Supabase

1. Create a project and open the SQL editor.
2. Run `supabase/migrations/001_init.sql`, `supabase/migrations/002_trading_plans.sql`, and `supabase/migrations/003_notifications.sql`.
3. Set:

```
SUPABASE_URL=https://<project>.supabase.co
SUPABASE_SERVICE_ROLE_KEY=...
```

If these are blank, Pulse Quant stores snapshots, option walls, signals, outcomes, fundamentals, and events in memory.

Tables:

- `market_snapshots`
- `option_chain_walls`
- `signals`
- `signal_outcomes`
- `stock_fundamentals`
- `news_events`
- `trading_plans`
- `notifications`

## Telegram

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
2. Send the bot a message, then read `chat.id` from `https://api.telegram.org/bot<token>/getUpdates`.
3. Set:

```
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
TELEGRAM_MIN_SCORE=75
TELEGRAM_SIGNAL_COOLDOWN_SECONDS=900
```

Alerts are HTML-formatted and de-duplicated by instrument, direction, strike, and trigger. Regime and high-impact event messages use a separate cooldown so the desk is not spammed. `POST /api/plan/alert` sends the EOD / pre-market digest, including the Highly Bullish / Bullish for Tomorrow block.

The same events also land in the in-app notification center: bell badge, slide-over feed, toasts, optional browser desktop notifications, and an alert chime.

## Scanning model

Each cycle scores a setup across:

1. **HTF 15m/30m** — EMA stack, SuperTrend, ADX regime, BOS/CHoCH
2. **Reference levels** — CPR, PDH/PDL/PDC, ORB, VWAP and standard-deviation bands
3. **LTF 1m/5m** — RVOL, Bollinger/Keltner squeeze, RSI/MACD/Stoch ignition, VWAP/EMA pullback, ATR stops
4. **Option chain** — OI, change in OI, buildup/unwinding, PCR shift, IV skew, max pain, walls, delta strike selection, India VIX
5. **Breadth & sectors** — weighted Nifty advance/decline and sector rotation
6. **Financials & events** — quality/valuation filter plus RBI/EIA/earnings gating

Only setups above `SIGNAL_SCORE_THRESHOLD` (default 72) are emitted, with entry, stop, T1/T2/T3, R:R, confluence score, and reasons.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Runtime, data mode, persistence |
| `GET /api/dashboard` | Full desk snapshot |
| `GET /api/signals` | Latest high-conviction signals |
| `GET /api/options/NIFTY` | Option-chain intelligence |
| `GET /api/news` | Event radar |
| `POST /api/scan` | Force a scan cycle |
| `GET /api/plan` | Latest next-day / pre-market trading plan |
| `POST /api/plan/generate` | Rebuild the trading plan |
| `POST /api/plan/alert` | Format and optionally send the Telegram plan digest |
| `GET /api/notifications` | In-app alert feed (`unread=true` supported) |
| `POST /api/notifications/{id}/read` | Mark one notification read |
| `POST /api/notifications/read-all` | Mark the full feed read |
| `WS /ws/live` | Live dashboard snapshots |

## Disclaimer

Pulse Quant is a personal research and alerting tool. It is not investment advice, not a broker, and not an order-execution system. Indian markets involve substantial risk of loss.
