"""
signal_history.py — Signal Stability Tracker  (v2.4 — Quality Trades)

Tracks every signal check per stock with timestamps.

Stability tiers:
  🟢 INSTANT   — Tier 1 + Conf ≥80% + R:R ≥1.5 + Volume ≥1.5x
  🟡 CONFIRMED — Same signal stable for 5+ min
  ⚪ STABLE    — Same signal stable for 15+ min
  ⚠️ UNSTABLE  — 2+ flips in 30 min → DO NOT TRADE
  🆕 NEW       — too early to call

Quality Trade (v2.4) — the strictest filter, must pass ALL of:
  HARD STOPS (any fail → reject):
    1. Time after 10:30 AM
    2. Nifty NOT choppy (condition != 'choppy')
    3. NOT fighting the tide (regime_aligned != False)
    4. Stability tier NOT UNSTABLE
    5. R:R ≥ 1.5

  QUALITY CHECKS (want all):
    6. Confidence ≥ 70% (post-regime)
    7. Stock condition TRENDING (adx ≥ 25)
    8. Volume ≥ 1.5×
    9. Tier 1 pattern present
   10. Tier is proven (INSTANT / CONFIRMED / STABLE — not NEW/UNSTABLE)
   11. Signal aligned with Supertrend

Signals that pass all hard stops AND at least 5/6 quality checks
are logged as Quality Trades and can be manually marked as "traded".
"""

import os, json, time
from datetime import datetime, timedelta
from collections import defaultdict, deque
from typing import Optional, List, Dict
import threading

_DATA_DIR = os.environ.get('DATA_DIR', os.path.dirname(__file__))
HIST_FILE  = os.path.join(_DATA_DIR, 'signal_history.json')
STAR_FILE  = os.path.join(_DATA_DIR, 'star_trades.json')
QUAL_FILE  = os.path.join(_DATA_DIR, 'quality_trades.json')

_history: Dict[str, deque] = defaultdict(lambda: deque(maxlen=30))
_star_trades: List[dict] = []
_quality_trades: List[dict] = []
_lock = threading.Lock()
_today: Optional[str] = None


# ─────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────

def _check_day_rollover():
    global _today, _history, _star_trades, _quality_trades
    now_date = datetime.now().strftime('%Y-%m-%d')
    if _today != now_date:
        _today = now_date
        _history.clear()
        _star_trades = []
        _quality_trades = []
        # Load today's persisted data
        try:
            if os.path.exists(HIST_FILE):
                data = json.load(open(HIST_FILE))
                if data.get('date') == now_date:
                    for sym, checks in data.get('history', {}).items():
                        _history[sym] = deque(checks, maxlen=30)
        except Exception:
            pass
        try:
            if os.path.exists(STAR_FILE):
                data = json.load(open(STAR_FILE))
                if data.get('date') == now_date:
                    _star_trades = data.get('trades', [])
        except Exception:
            pass
        try:
            if os.path.exists(QUAL_FILE):
                data = json.load(open(QUAL_FILE))
                if data.get('date') == now_date:
                    _quality_trades = data.get('trades', [])
        except Exception:
            pass


def _persist():
    try:
        with open(HIST_FILE, 'w') as f:
            json.dump({'date': _today,
                       'history': {sym: list(checks) for sym, checks in _history.items()}},
                      f, indent=2)
        with open(STAR_FILE, 'w') as f:
            json.dump({'date': _today, 'trades': _star_trades}, f, indent=2)
        with open(QUAL_FILE, 'w') as f:
            json.dump({'date': _today, 'trades': _quality_trades}, f, indent=2)
    except Exception as e:
        print(f"[History] persist error: {e}")


# ─────────────────────────────────────────────────────
# Quality Trade checker — returns detailed pass/fail dict
# ─────────────────────────────────────────────────────

def _quality_checks(signal: str, confidence: int, rr: float, tier: str,
                    has_tier1: bool, vol_ratio: float, signal_data: dict,
                    candle_dt: Optional[datetime] = None) -> dict:
    """
    Evaluate all quality checks.  Returns:
      - hard_stops: list of {name, pass, reason}
      - quality_checks: list of {name, pass, reason}
      - hard_stop_failed: bool
      - quality_score: int (0–6)
      - is_quality_trade: bool (hard stops OK + quality_score >= 5)

    candle_dt: if provided (backtest), the time hard-stop uses this candle's
    timestamp instead of the wall clock. Live scans omit it → uses now().
    """
    now = candle_dt if candle_dt is not None else datetime.now()
    hour, minute = now.hour, now.minute
    mins_now = hour * 60 + minute   # minutes since midnight (IST)

    indicators   = signal_data.get('indicators', {})
    regime_check = signal_data.get('regime_check', {})
    regime_dict  = signal_data.get('regime', {})

    # Nifty condition (overall choppiness)
    nifty_condition = regime_dict.get('condition', 'unknown')      # trending/weak/choppy
    regime_aligned  = regime_check.get('aligned')                  # True/False/None

    # Stock-level ADX (its own ADX from indicators.py; fall back to index ADX)
    stock_adx = indicators.get('adx', None)
    if stock_adx is None:
        stock_adx = regime_dict.get('adx', 0)

    # Supertrend alignment — indicators.py stores st_trend as int (1=bull, -1=bear, 0=neutral)
    st_trend      = indicators.get('st_trend', 0)
    st_label      = 'BULL' if st_trend == 1 else 'BEAR' if st_trend == -1 else 'NEUTRAL'
    supertrend_ok = (signal == 'BUY'   and st_trend == 1) or \
                    (signal == 'SHORT' and st_trend == -1)

    # ── HARD STOPS (ALL 5 must pass — no exceptions) ──
    hard = []

    # 1. Time window: 10:30 AM ≤ entry < 3:00 PM
    #    Strictly BEFORE 15:00 — a trade entered at/after 3:00 PM has no time to
    #    work before the 3:30 close and just gets force-closed.
    OPEN_OK  = 10 * 60 + 30      # 10:30
    CLOSE_OK = 15 * 60           # 15:00 (3:00 PM) — exclusive
    in_window = (OPEN_OK <= mins_now < CLOSE_OK)
    if mins_now < OPEN_OK:
        time_reason = f"{now.strftime('%H:%M')} — ❌ Too early, skip 9:15-10:30 chaos"
    elif mins_now >= CLOSE_OK:
        time_reason = f"{now.strftime('%H:%M')} — ❌ 3:00 PM or later, no time before close"
    else:
        time_reason = f"{now.strftime('%H:%M')} — ✅ within 10:30 AM–3:00 PM window"
    hard.append({
        'name': '⏰ Time 10:30 AM–before 3:00 PM',
        'pass': in_window,
        'reason': time_reason
    })

    # 2. Nifty not choppy
    not_choppy = (nifty_condition != 'choppy')
    hard.append({
        'name': '🌊 Nifty NOT choppy',
        'pass': not_choppy,
        'reason': f"Market: {nifty_condition.upper()} — {'✅ OK to trade' if not_choppy else '❌ CHOPPY market, close laptop'}"
    })

    # 3. Aligned WITH the Nifty tide (Option A — strict trend-following)
    #    aligned True  = signal agrees with Nifty direction → pass
    #    aligned False = fighting the tide → block
    #    aligned None  = Nifty sideways/no clear direction → block (no tide to follow)
    actively_aligned = (regime_aligned is True)
    if regime_aligned is True:
        align_reason = '✅ Signal aligned with Nifty tide'
    elif regime_aligned is False:
        align_reason = f'❌ {regime_check.get("warning", "Fighting the tide")}'
    else:
        align_reason = '❌ Nifty SIDEWAYS — no clear tide to trade with'
    hard.append({
        'name': '🌊 Aligned with Nifty tide',
        'pass': actively_aligned,
        'reason': align_reason
    })

    # 4. Tier not UNSTABLE
    not_unstable = (tier != 'UNSTABLE')
    hard.append({
        'name': '📊 Tier not UNSTABLE',
        'pass': not_unstable,
        'reason': f"Tier: {tier} — {'✅ stable enough' if not_unstable else '❌ 2+ flips, UNSTABLE, skip'}"
    })

    # 5. R:R >= 1.5
    rr_ok = (rr >= 1.5)
    hard.append({
        'name': '⚖️ R:R ≥ 1.5',
        'pass': rr_ok,
        'reason': f"R:R = {rr:.2f} — {'✅' if rr_ok else '❌ Too low'}"
    })

    hard_stop_failed = any(not h['pass'] for h in hard)

    # ── QUALITY CHECKS ──
    qual = []

    # 6. Confidence >= 70%
    conf_ok = (confidence >= 70)
    qual.append({
        'name': '💯 Confidence ≥ 70%',
        'pass': conf_ok,
        'reason': f"Conf = {confidence}% — {'✅' if conf_ok else '❌ Below threshold'}"
    })

    # 7. Stock TRENDING (ADX ≥ 25)
    trending_ok = (stock_adx >= 25)
    qual.append({
        'name': '📈 Stock TRENDING (ADX ≥ 25)',
        'pass': trending_ok,
        'reason': f"ADX = {stock_adx:.0f} — {'✅ Trending' if trending_ok else '❌ Choppy/weak trend'}"
    })

    # 8. Volume >= 1.5×
    vol_ok = (vol_ratio >= 1.5)
    qual.append({
        'name': '📦 Volume ≥ 1.5×',
        'pass': vol_ok,
        'reason': f"Vol = {vol_ratio:.2f}× — {'✅ Good conviction' if vol_ok else '❌ Low volume (no conviction)'}"
    })

    # 9. Tier 1 pattern
    tier1_ok = has_tier1
    qual.append({
        'name': '⭐ Tier 1 pattern',
        'pass': tier1_ok,
        'reason': '✅ Has Tier 1 pattern' if tier1_ok else '❌ No Tier 1 pattern'
    })

    # 10. Tier is proven (INSTANT / CONFIRMED / STABLE — not NEW or UNSTABLE)
    #     STABLE = held 15+ min with zero flips = most proven; late-entry risk is
    #     handled by the R:R hard stop, not by excluding the tier.
    tier_ok = (tier in ('INSTANT', 'CONFIRMED', 'STABLE'))
    qual.append({
        'name': '🏆 Tier proven (not NEW/UNSTABLE)',
        'pass': tier_ok,
        'reason': f"Tier: {tier} — {'✅ proven' if tier_ok else '❌ Need INSTANT/CONFIRMED/STABLE (not NEW)'}"
    })

    # 11. Supertrend aligned
    qual.append({
        'name': '🔮 Supertrend aligned',
        'pass': supertrend_ok,
        'reason': (f"✅ {signal} with {st_label} supertrend"
                   if supertrend_ok
                   else f"❌ Signal {signal} but supertrend is {st_label}")
    })

    quality_score = sum(1 for q in qual if q['pass'])

    # Quality trade: all hard stops pass + 5+ of 6 quality checks
    is_quality = (not hard_stop_failed) and (quality_score >= 5)

    return {
        'hard_stops':       hard,
        'quality_checks':   qual,
        'hard_stop_failed': hard_stop_failed,
        'quality_score':    quality_score,
        'is_quality_trade': is_quality,
        'evaluated_at':     now.strftime('%H:%M:%S'),
    }


# ─────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────

def record_check(symbol: str, signal_data: dict) -> dict:
    """
    Record a signal check. Returns stability + quality info.
    """
    _check_day_rollover()

    with _lock:
        now = datetime.now()
        signal     = signal_data.get('signal', 'WAIT')
        confidence = signal_data.get('confidence', 0)
        rr         = signal_data.get('rr', 0)
        has_tier1  = signal_data.get('has_tier1_pattern', False)
        vol_ratio  = signal_data.get('indicators', {}).get('vol_ratio', 1.0)

        check = {
            'time':       now.isoformat(),
            'signal':     signal,
            'confidence': confidence,
            'rr':         rr,
            'has_tier1':  has_tier1,
            'vol_ratio':  vol_ratio,
            'entry':      signal_data.get('entry', 0),
            'sl':         signal_data.get('sl', 0),
            't1':         signal_data.get('t1', 0),
        }
        _history[symbol].append(check)

        checks = list(_history[symbol])

        # Signal age
        signal_age_min = 0
        for c in reversed(checks):
            if c['signal'] == signal:
                signal_age_min = (now - datetime.fromisoformat(c['time'])).total_seconds() / 60
            else:
                break

        # Flip count (last 30 min)
        flip_count = 0
        last_sig   = None
        cutoff     = now - timedelta(minutes=30)
        for c in checks:
            t = datetime.fromisoformat(c['time'])
            if t < cutoff:
                continue
            if last_sig and c['signal'] != last_sig and 'WAIT' not in (last_sig, c['signal']):
                flip_count += 1
            last_sig = c['signal']

        # Stability tier
        if signal == 'WAIT':
            tier = 'WAIT'
        elif has_tier1 and confidence >= 80 and rr >= 1.5 and vol_ratio >= 1.5:
            tier = 'INSTANT'
        elif signal_age_min >= 15 and flip_count == 0:
            tier = 'STABLE'
        elif signal_age_min >= 5 and flip_count <= 1:
            tier = 'CONFIRMED'
        elif flip_count >= 2:
            tier = 'UNSTABLE'
        else:
            tier = 'NEW'

        # Star trade (existing logic — unchanged)
        is_star = (tier in ('INSTANT', 'CONFIRMED', 'STABLE')
                   and confidence >= 70 and rr >= 1.5 and has_tier1)

        if is_star:
            recent_dup = False
            for st in _star_trades[-20:]:
                if (st['symbol'] == symbol and st['signal'] == signal
                        and (now - datetime.fromisoformat(st['time'])).total_seconds() < 600):
                    recent_dup = True
                    break
            if not recent_dup:
                _star_trades.append({
                    'time':           now.isoformat(),
                    'time_display':   now.strftime('%H:%M:%S'),
                    'symbol':         symbol,
                    'signal':         signal,
                    'confidence':     confidence,
                    'rr':             rr,
                    'tier':           tier,
                    'entry':          signal_data.get('entry', 0),
                    'sl':             signal_data.get('sl', 0),
                    't1':             signal_data.get('t1', 0),
                    't2':             signal_data.get('t2', 0),
                    'profit_pct':     signal_data.get('profit_pct', 0),
                    'risk_pct':       signal_data.get('risk_pct', 0),
                    'primary_reason': signal_data.get('primary_reason', ''),
                    'vol_ratio':      round(vol_ratio, 2),
                    'last_price':     signal_data.get('last_price', 0),
                })

        # ── Quality Trade (v2.4) — builds STRICTLY ON TOP of Star Trades ──
        # A signal can only become a Quality Trade if it is ALREADY a Star Trade,
        # AND passes ALL 5 hard stops, AND passes ≥5 of 6 quality checks.
        qc = _quality_checks(signal, confidence, rr, tier, has_tier1, vol_ratio, signal_data)

        is_quality = is_star and qc['is_quality_trade'] and signal != 'WAIT'

        if is_quality:
            recent_dup = False
            for qt in _quality_trades[-20:]:
                if (qt['symbol'] == symbol and qt['signal'] == signal
                        and (now - datetime.fromisoformat(qt['time'])).total_seconds() < 600):
                    recent_dup = True
                    break
            if not recent_dup:
                _quality_trades.append({
                    'time':            now.isoformat(),
                    'time_display':    now.strftime('%H:%M:%S'),
                    'candle_time':     signal_data.get('last_time', ''),
                    'symbol':          symbol,
                    'signal':          signal,
                    'confidence':      confidence,
                    'rr':              rr,
                    'tier':            tier,
                    'entry':           signal_data.get('entry', 0),
                    'sl':              signal_data.get('sl', 0),
                    't1':              signal_data.get('t1', 0),
                    't2':              signal_data.get('t2', 0),
                    'profit_pct':      signal_data.get('profit_pct', 0),
                    'risk_pct':        signal_data.get('risk_pct', 0),
                    'primary_reason':  signal_data.get('primary_reason', ''),
                    'vol_ratio':       round(vol_ratio, 2),
                    'last_price':      signal_data.get('last_price', 0),
                    'quality_score':   qc['quality_score'],
                    'hard_stops':      qc['hard_stops'],
                    'quality_checks':  qc['quality_checks'],
                    'traded':          False,   # user marks this via UI
                    'trade_outcome':   None,    # WIN / LOSS / SKIP — user fills
                    'trade_note':      '',
                })

        if len(checks) % 5 == 0:
            _persist()

        return {
            'stability_tier':    tier,
            'signal_age_min':    round(signal_age_min, 1),
            'flip_count':        flip_count,
            'is_star_trade':     is_star,
            'is_quality_trade':  is_quality,
            'quality_score':     qc['quality_score'],
            'quality_checks':    qc,
            'check_count':       len(checks),
        }


def get_history(symbol: str, minutes: int = 30) -> list:
    _check_day_rollover()
    with _lock:
        checks = list(_history.get(symbol, []))
        cutoff = datetime.now() - timedelta(minutes=minutes)
        return [c for c in checks if datetime.fromisoformat(c['time']) >= cutoff]


def get_star_trades(limit: int = 50) -> list:
    _check_day_rollover()
    with _lock:
        return list(reversed(_star_trades[-limit:]))


def get_quality_trades(limit: int = 100) -> list:
    _check_day_rollover()
    with _lock:
        return list(reversed(_quality_trades[-limit:]))


def mark_quality_trade(symbol: str, signal_time: str, traded: bool,
                       outcome: Optional[str] = None, note: str = '') -> bool:
    """Mark a quality trade as executed and optionally record outcome."""
    _check_day_rollover()
    with _lock:
        for qt in _quality_trades:
            if qt['symbol'] == symbol and qt['time'] == signal_time:
                qt['traded']       = traded
                qt['trade_outcome'] = outcome  # 'WIN' | 'LOSS' | 'SKIP' | None
                qt['trade_note']   = note
                _persist()
                return True
        return False


def clear_history(symbol: Optional[str] = None):
    with _lock:
        if symbol:
            _history.pop(symbol, None)
        else:
            _history.clear()
            _star_trades.clear()
            _quality_trades.clear()
        _persist()


def get_stats() -> dict:
    _check_day_rollover()
    with _lock:
        instant   = sum(1 for t in _star_trades if t['tier'] == 'INSTANT')
        confirmed = sum(1 for t in _star_trades if t['tier'] == 'CONFIRMED')
        stable    = sum(1 for t in _star_trades if t['tier'] == 'STABLE')
        q_traded  = sum(1 for t in _quality_trades if t.get('traded'))
        q_wins    = sum(1 for t in _quality_trades if t.get('trade_outcome') == 'WIN')
        q_losses  = sum(1 for t in _quality_trades if t.get('trade_outcome') == 'LOSS')
        return {
            'total_star_trades':    len(_star_trades),
            'total_quality_trades': len(_quality_trades),
            'instant':    instant,
            'confirmed':  confirmed,
            'stable':     stable,
            'quality_traded':  q_traded,
            'quality_wins':    q_wins,
            'quality_losses':  q_losses,
            'symbols_tracked': len(_history),
            'date': _today,
        }


# Initialize on import
_check_day_rollover()
