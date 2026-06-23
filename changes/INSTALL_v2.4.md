# NSE Signal Engine v2.4 — Final Install (Quality Trades + Backtest)

Download these 3 files and apply them to `C:\Users\ashya\Videos\NSE_Signal_Engine\`

---

## ✅ STEP 1 — Replace `signal_history.py`
Overwrite the existing file completely with the new `signal_history.py`.
(No other files import anything new from it that breaks.)

## ✅ STEP 2 — Edit `app.py` (2 changes)

**Change A** — find this import (near top, ~line 47):
```python
from signal_history import (record_check, get_history, get_star_trades, 
                              clear_history, get_stats)
```
Replace with:
```python
from signal_history import (record_check, get_history, get_star_trades,
                              get_quality_trades, mark_quality_trade,
                              clear_history, get_stats)
```

**Change B** — open `app_quality_routes.py`, copy ALL of it, and paste it into
`app.py` directly BEFORE this line:
```python
@app.route('/api/market_regime')
```

## ✅ STEP 3 — Replace `static/index.html`
Overwrite with the new `index.html`. (Everything is already merged in — the two
new tabs, the JS, auto-scan, sound alerts, candle time.)

---

## ✅ STEP 4 — Run as usual
```
cd "C:\Users\ashya\Videos\NSE_Signal_Engine"
python test_upstox_official.py    # daily token
python app.py
```
Open http://localhost:5000 → you'll see two new tabs:
**🏆 Quality Trades** and **🔬 Quality Backtest**

---

## What's verified and final in this version

**Quality Trade = strict layer on top of Star Trades.** A signal qualifies only if:
1. It's already a Star Trade (INSTANT/CONFIRMED/STABLE + conf≥70 + R:R≥1.5 + Tier 1 pattern)
2. Passes ALL 5 hard stops (no exceptions)
3. Scores 5/6 or 6/6 on quality checks

**5 Hard Stops (all mandatory):**
- ⏰ Time 10:30 AM – 3:00 PM
- 🌊 Nifty NOT choppy
- 🌊 Not fighting the tide
- 📊 Tier not UNSTABLE
- ⚖️ R:R ≥ 1.5

**6 Quality Checks (need 5):**
- 💯 Confidence ≥ 70%
- 📈 Stock ADX ≥ 25
- 📦 Volume ≥ 1.5×
- ⭐ Tier 1 pattern
- 🏆 Proven tier (INSTANT/CONFIRMED/STABLE — not NEW/UNSTABLE)
- 🔮 Supertrend aligned

**Tiers that can be quality:** INSTANT, CONFIRMED, STABLE (not NEW, not UNSTABLE)

**New files auto-created at runtime:** `quality_trades.json` (resets daily)

---

## Bugs fixed in this version (vs first v2.4 draft)
1. Supertrend check was reading the wrong key (`supertrend` string) — it always failed.
   Now reads `st_trend` (int) correctly. Quality trades can now hit a true 6/6.
2. Time window had no upper bound — now hard-bounded to 10:30 AM–3:00 PM.
3. STABLE tier was being penalized — now accepted (it's the most-proven tier;
   late-entry risk is handled by the R:R hard stop instead).
4. Quality is now a strict subset of Star Trades (requires is_star), so it can
   never produce stray trades that aren't already star-qualified.
5. Candle time is now stored and displayed on each quality trade card.

## Honest reminder
Quality Trades removes noise — it does not create edge. Run the Quality Backtest
on 5–10 past dates and compare its win rate to your Star Trades EOD before trusting
it with real money. Expect 0 trades on choppy days (by design) and roughly 3–12 on
trending days. Paper-trade for 2–3 weeks and let your own track record prove the edge.
