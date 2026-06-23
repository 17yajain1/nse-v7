# NSE Intraday Signal Engine v2.3 (FINAL)
### Upstox Live · Patterns · Star Trades · Market Regime · Choppiness Meter · Self-Calibration

## ☀️ DAILY ROUTINE
```
python test_upstox_official.py    # token (24h)
python app.py                     # start engine
```

## 🎯 ALL FEATURES

### Core Strategy (unchanged)
- 15+ chart patterns (Tier 1/2/3, Kirkpatrick-weighted)
- 9 indicators: EMA, RSI, MACD, VWAP, Bollinger, Stochastic, Supertrend, OBV, Volume

### v2.1 — Star Trades + Stability
- ⭐ Star Trades tab: auto-scans Nifty 100 every 5 min
- Signal stability tiers: INSTANT / CONFIRMED / STABLE / UNSTABLE
- 30-min signal history per stock
- Sound + browser alerts for INSTANT signals
- EOD Report: win/loss analysis with segments

### v2.2 — Market Regime + Risk Fixes
- 📈 Market Regime Filter: checks Nifty trend (5m+15m) before trusting signals
- ⚠️ "Fighting the Tide" warning when signal opposes index direction
- Confidence auto-adjusts: aligned +5, fighting tide -12 to -20
- Min SL distance = 1× ATR (no more razor-thin noise-stops)

### v2.3 — Choppiness Meter (NEW)
- 🌊 ADX + Choppiness Index added
- Market condition gauge: 🟢 TRENDING / 🟡 WEAK / 🔴 CHOPPY
- Shows for BOTH overall Nifty AND each individual stock
- In choppy markets: confidence reduced 15%, big red "DO NOT TRADE" warning
- "CHOPPY" = breakout signals fail → wait for clear trend

### Self-Calibration
- 💾 Save EOD results to permanent Track Record
- 📈 My Track Record: YOUR actual win rate per confidence band / tier / direction
- After 20+ trades: marks each "TRUSTED ✅" or "UNDERPERFORMING 🚫"

## 🚦 HOW TO READ THE SIGNALS

Before trading, check in order:
1. **Choppiness**: Is Nifty 🔴 CHOPPY? → DON'T TRADE. Wait.
2. **Regime**: Is your signal ✅ ALIGNED with Nifty trend? If ⚠️ fighting tide → skip.
3. **Stock condition**: Is the specific stock 🟢 TRENDING (ADX≥25)?
4. **Stability**: Is it 🟢 INSTANT or 🟡 CONFIRMED? (not 🆕 NEW or ⚠️ UNSTABLE)
5. **Volume**: Is vol_ratio ≥1.5x? (conviction check)
6. **R:R**: ≥1.5? (now guaranteed)

Only trade when MOST of these align. Quality over quantity.

## ⚠️ MARKET CONDITION GUIDE

| ADX | Choppiness | Condition | Action |
|-----|-----------|-----------|--------|
| ≥25 | <45 | 🟢 TRENDING | Trade breakouts/momentum |
| 20-25 | 45-61 | 🟡 WEAK | Only strongest setups |
| <20 | >61 | 🔴 CHOPPY | DON'T trade — breakouts fail |

## ⚠️ DISCLAIMER
Decision-support tool, not financial advice. Paper trade first. 
Let Track Record prove edge over 30+ trades before risking real money.
Most intraday traders lose money — if your data shows no edge, accept it.
