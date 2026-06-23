"""
signal_engine.py — Master Signal Generator

STRATEGY PHILOSOPHY:
  Patterns are PRIMARY (chart tells the story).
  Indicators are SECONDARY (confirm or deny the story).

  Signal = Pattern Score × Pattern Tier Weight + Indicator Confirmation Score
  
  A TIER 1 pattern alone can fire a signal.
  A TIER 2 pattern needs 1+ indicator confirmation.
  A TIER 3 pattern needs 2+ indicator confirmations.

  Confidence = f(pattern quality, indicator alignment, volume, tier)
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import List, Optional
from indicators import IndicatorSet, compute_indicators, ind_to_dict
from patterns import Pattern, detect_patterns, patterns_to_dict

@dataclass
class SignalResult:
    symbol: str = ''
    signal: str = 'WAIT'        # BUY | SHORT | WAIT
    confidence: int = 0
    bull_score: float = 0
    bear_score: float = 0
    # Trade levels
    entry: float = 0; sl: float = 0; t1: float = 0; t2: float = 0
    rr: float = 0; profit_pct: float = 0; risk_pct: float = 0
    atr: float = 0
    # Analysis
    primary_reason: str = ''    # THE main reason for signal
    indicator_signals: list = field(default_factory=list)
    patterns: list = field(default_factory=list)
    indicators: dict = field(default_factory=dict)
    # Meta
    last_price: float = 0; last_time: str = ''
    candles_used: int = 0; data_source: str = ''
    is_demo: bool = False
    # Tier 1 flag
    has_tier1_pattern: bool = False
    # Choppiness / market condition (Yash's chop detector)
    market_condition: str = 'unknown'
    adx: float = 0
    chop: float = 50
    chop_warning: str = ''
    target_note: str = ''


def generate_signal(df: pd.DataFrame, symbol: str = '',
                    data_source: str = '') -> SignalResult:
    """
    Master signal engine. Patterns are weighted higher than indicators.
    Returns full SignalResult with reasoning.
    """
    result = SignalResult(symbol=symbol, data_source=data_source)

    if len(df) < 20:
        result.primary_reason = 'Insufficient data (need 20+ candles)'
        return result

    # ── Step 1: Compute all indicators ──
    ind = compute_indicators(df)
    result.indicators = ind_to_dict(ind)
    result.last_price = round(float(df['Close'].iloc[-1]), 2)
    result.last_time  = str(df.index[-1])
    result.candles_used = len(df)
    result.atr = round(max(ind.atr, ind.price * 0.003), 2)

    # ── Step 2: Detect all patterns ──
    pats = detect_patterns(df)
    result.patterns = patterns_to_dict(pats)
    result.has_tier1_pattern = any(p.tier == 1 for p in pats)

    bull_score = 0.0
    bear_score = 0.0

    # Pattern scores — WEIGHTED BY TIER
    tier_weight = {1: 1.5, 2: 1.0, 3: 0.5}
    tier1_bull = tier1_bear = 0
    for p in pats:
        w = tier_weight[p.tier]
        if p.type == 'bull':
            bull_score += p.score * w
            if p.tier == 1: tier1_bull += p.score
        elif p.type == 'bear':
            bear_score += p.score * w
            if p.tier == 1: tier1_bear += p.score

    # ── Step 3: Indicator signals ──
    signals = []
    price = ind.price

    # --- EMA TREND (weight 25) ---
    e9, e21, e50 = ind.ema9, ind.ema21, ind.ema50
    if e9>e21>e50 and price>e9:
        bull_score += 25
        signals.append({'type':'bull','cat':'EMA Trend',
            'text':f'Perfect bull EMA stack: 9({e9:.0f}) > 21({e21:.0f}) > 50({e50:.0f}) + price above all'})
    elif e9<e21<e50 and price<e9:
        bear_score += 25
        signals.append({'type':'bear','cat':'EMA Trend',
            'text':f'Perfect bear EMA stack: 9({e9:.0f}) < 21({e21:.0f}) < 50({e50:.0f}) + price below all'})
    elif price>e9 and price>e21:
        bull_score += 13
        signals.append({'type':'bull','cat':'EMA Trend',
            'text':f'Price above EMA9({e9:.0f}) & EMA21({e21:.0f}) — short-term bullish'})
    elif price<e9 and price<e21:
        bear_score += 13
        signals.append({'type':'bear','cat':'EMA Trend',
            'text':f'Price below EMA9({e9:.0f}) & EMA21({e21:.0f}) — short-term bearish'})
    elif abs(price-e50)/e50 < 0.003:
        signals.append({'type':'neutral','cat':'EMA Trend',
            'text':f'Price testing EMA50({e50:.0f}) — key decision zone'})

    # --- VWAP (weight 22) ---
    vw = ind.vwap
    if vw > 0:
        if price > vw*1.002:
            bull_score += 22
            signals.append({'type':'bull','cat':'VWAP',
                'text':f'Price {price:.1f} ABOVE VWAP {vw:.1f} — institutions net buyers. Bullish intraday bias'})
        elif price < vw*0.998:
            bear_score += 22
            signals.append({'type':'bear','cat':'VWAP',
                'text':f'Price {price:.1f} BELOW VWAP {vw:.1f} — institutions net sellers. Bearish intraday bias'})
        else:
            signals.append({'type':'neutral','cat':'VWAP',
                'text':f'Price at VWAP {vw:.1f} — battleground. Wait for decisive break'})

    # --- SUPERTREND (weight 22) ---
    if ind.st_trend == 1:
        bull_score += 22
        signals.append({'type':'bull','cat':'Supertrend',
            'text':f'Supertrend BULLISH — dynamic support at {ind.st_val:.1f}. Trend is UP'})
    elif ind.st_trend == -1:
        bear_score += 22
        signals.append({'type':'bear','cat':'Supertrend',
            'text':f'Supertrend BEARISH — resistance at {ind.st_val:.1f}. Trend is DOWN'})

    # --- RSI (weight 22) ---
    r = ind.rsi
    if not np.isnan(r):
        if r < 30:
            bull_score += 22
            signals.append({'type':'bull','cat':'RSI',
                'text':f'RSI {r:.1f} — OVERSOLD. High-probability reversal zone'})
        elif r > 70:
            bear_score += 22
            signals.append({'type':'bear','cat':'RSI',
                'text':f'RSI {r:.1f} — OVERBOUGHT. Mean reversion likely'})
        elif 55 < r < 70:
            bull_score += 11
            signals.append({'type':'bull','cat':'RSI',
                'text':f'RSI {r:.1f} — Bullish momentum zone (55-70)'})
        elif 30 < r < 45:
            bear_score += 11
            signals.append({'type':'bear','cat':'RSI',
                'text':f'RSI {r:.1f} — Bearish momentum zone (30-45)'})

    # --- MACD (weight 18) ---
    mc, ms = ind.macd, ind.macd_signal
    if not (np.isnan(mc) or np.isnan(ms)):
        if mc > ms and mc > 0:
            bull_score += 20
            signals.append({'type':'bull','cat':'MACD',
                'text':f'MACD ({mc:.2f}) bullish crossover ABOVE zero — confirmed uptrend'})
        elif mc > ms and mc < 0:
            bull_score += 10
            signals.append({'type':'bull','cat':'MACD',
                'text':f'MACD ({mc:.2f}) bullish crossover below zero — early reversal'})
        elif mc < ms and mc < 0:
            bear_score += 20
            signals.append({'type':'bear','cat':'MACD',
                'text':f'MACD ({mc:.2f}) bearish crossover BELOW zero — confirmed downtrend'})
        elif mc < ms and mc > 0:
            bear_score += 10
            signals.append({'type':'bear','cat':'MACD',
                'text':f'MACD ({mc:.2f}) bearish crossover above zero — momentum fading'})

    # --- BOLLINGER BANDS (weight 14) ---
    bbu, bbl, bbm = ind.bb_upper, ind.bb_lower, ind.bb_mid
    if bbu > 0:
        if price > bbu:
            bear_score += 14
            signals.append({'type':'bear','cat':'Bollinger',
                'text':f'Price above BB Upper ({bbu:.1f}) — overextended. Mean reversion likely'})
        elif price < bbl:
            bull_score += 16
            signals.append({'type':'bull','cat':'Bollinger',
                'text':f'Price below BB Lower ({bbl:.1f}) — oversold stretch. Snap-back likely'})
        elif ind.bb_width < 0.015:
            signals.append({'type':'neutral','cat':'Bollinger',
                'text':f'BB Squeeze — volatility at minimum. BIG breakout imminent'})
        elif price > bbm:
            bull_score += 7
            signals.append({'type':'bull','cat':'Bollinger',
                'text':f'Price in upper BB half — bullish bias'})
        else:
            bear_score += 7

    # --- STOCHASTIC (weight 15) ---
    sk, sd = ind.stoch_k, ind.stoch_d
    if not (np.isnan(sk) or np.isnan(sd)):
        if sk < 20 and sd < 20:
            bull_score += 16
            signals.append({'type':'bull','cat':'Stochastic',
                'text':f'Stoch K({sk:.0f}) & D({sd:.0f}) both OVERSOLD — reversal high probability'})
        elif sk > 80 and sd > 80:
            bear_score += 16
            signals.append({'type':'bear','cat':'Stochastic',
                'text':f'Stoch K({sk:.0f}) & D({sd:.0f}) both OVERBOUGHT — reversal high probability'})
        elif sk > sd and sk < 80:
            bull_score += 8
            signals.append({'type':'bull','cat':'Stochastic',
                'text':f'Stoch K({sk:.0f}) crossing above D({sd:.0f}) — bullish momentum'})
        elif sk < sd and sk > 20:
            bear_score += 8
            signals.append({'type':'bear','cat':'Stochastic',
                'text':f'Stoch K({sk:.0f}) crossing below D({sd:.0f}) — bearish momentum'})

    # --- VOLUME (weight 18) ---
    vr = ind.vol_ratio
    cur = df.iloc[-1]
    is_bull_candle = cur.Close > cur.Open
    if vr > 2.0 and is_bull_candle:
        bull_score += 20
        signals.append({'type':'bull','cat':'Volume',
            'text':f'MASSIVE volume ({vr:.1f}x avg) on green candle — institutional accumulation!'})
    elif vr > 1.5 and is_bull_candle:
        bull_score += 14
        signals.append({'type':'bull','cat':'Volume',
            'text':f'High volume ({vr:.1f}x avg) on up candle — smart money buying'})
    elif vr > 2.0 and not is_bull_candle:
        bear_score += 20
        signals.append({'type':'bear','cat':'Volume',
            'text':f'MASSIVE volume ({vr:.1f}x avg) on red candle — institutional distribution!'})
    elif vr > 1.5 and not is_bull_candle:
        bear_score += 14
        signals.append({'type':'bear','cat':'Volume',
            'text':f'High volume ({vr:.1f}x avg) on down candle — smart money selling'})
    elif vr < 0.6:
        signals.append({'type':'neutral','cat':'Volume',
            'text':f'Low volume ({vr:.1f}x avg) — move lacks conviction. High false-signal risk'})

    # --- OBV ---
    if ind.obv_slope > 0.05:
        bull_score += 10
        signals.append({'type':'bull','cat':'OBV',
            'text':f'OBV rising — institutional accumulation confirmed by volume trend'})
    elif ind.obv_slope < -0.05:
        bear_score += 10
        signals.append({'type':'bear','cat':'OBV',
            'text':f'OBV falling — institutional distribution confirmed by volume trend'})

    # ── Step 4: Determine Final Signal ──
    result.bull_score = round(bull_score, 1)
    result.bear_score = round(bear_score, 1)
    result.indicator_signals = signals

    total = max(bull_score + bear_score, 1)
    edge  = bull_score - bear_score

    # Tier 1 patterns can fire signal with lower edge threshold
    t1_threshold = 25 if result.has_tier1_pattern else 35
    ind_threshold = 35

    if edge >= max(t1_threshold, ind_threshold if not result.has_tier1_pattern else 0):
        result.signal = 'BUY'
        raw_conf = 52 + min(40, int(edge/total*52))
    elif edge <= -max(t1_threshold, ind_threshold if not result.has_tier1_pattern else 0):
        result.signal = 'SHORT'
        raw_conf = 52 + min(40, int(-edge/total*52))
    elif result.has_tier1_pattern and abs(edge) >= t1_threshold:
        result.signal = 'BUY' if edge > 0 else 'SHORT'
        raw_conf = 50 + min(30, int(abs(edge)/total*40))
    else:
        result.signal = 'WAIT'
        raw_conf = max(20, 50 - abs(edge))

    # Confidence boosters
    if ind.st_trend == 1 and result.signal == 'BUY':  raw_conf = min(93, raw_conf+5)
    if ind.st_trend == -1 and result.signal == 'SHORT': raw_conf = min(93, raw_conf+5)
    if vr > 1.5 and result.signal != 'WAIT':          raw_conf = min(93, raw_conf+4)
    if result.has_tier1_pattern and result.signal != 'WAIT': raw_conf = min(93, raw_conf+4)
    if any(p.confirmed for p in pats):                raw_conf = min(95, raw_conf+5)

    # ── Choppiness penalty (Yash's chop-detection request) ──
    # In choppy markets, breakout signals fail — reduce confidence
    if ind.market_condition == 'choppy' and result.signal != 'WAIT':
        raw_conf = max(20, raw_conf - 15)
        result.chop_warning = f'Market choppy (ADX {ind.adx:.0f}, Chop {ind.chop:.0f}) — breakout signals unreliable'
    elif ind.market_condition == 'weak' and result.signal != 'WAIT':
        raw_conf = max(20, raw_conf - 7)
        result.chop_warning = f'Weak trend (ADX {ind.adx:.0f}) — be selective'
    else:
        result.chop_warning = ''

    result.confidence = min(95, raw_conf)
    result.market_condition = ind.market_condition
    result.adx = round(ind.adx, 1)
    result.chop = round(ind.chop, 1)

    # ── Step 5: Primary Reason ──
    t1_pats = [p for p in pats if p.tier==1 and p.type != 'neutral']
    t2_pats = [p for p in pats if p.tier==2 and p.type != 'neutral']
    top_ind = sorted(signals, key=lambda s: 1 if s['type'] in ('bull' if result.signal=='BUY' else ('bear',)) else 0, reverse=True)

    if t1_pats:
        lead = t1_pats[0]
        result.primary_reason = (
            f"PRIMARY: {lead.name} (Tier 1 — {lead.detail[:80]}...) "
            f"| {lead.entry_trigger}"
        )
    elif t2_pats and top_ind:
        lead = t2_pats[0]; li = top_ind[0]
        result.primary_reason = (
            f"PRIMARY: {lead.name} (Tier 2) + {li['cat']}: {li['text'][:60]}..."
        )
    elif top_ind:
        li = top_ind[0]
        result.primary_reason = f"Indicator-driven: {li['cat']}: {li['text']}"
    else:
        result.primary_reason = 'No clear signal — wait for confirmation'

    # ── Step 6: Trade Levels (R:R guaranteed ≥1.5) ──
    atr = result.atr
    # Tighter SL = 1.2x ATR for better R:R. T1 = 2x ATR. T2 = 3.5x ATR.
    # R:R = 2.0/1.2 = 1.67 (min). T2 R:R = 3.5/1.2 = 2.92.
    SL_MULT = 1.2
    T1_MULT = 2.0
    T2_MULT = 3.5

    if result.signal == 'BUY':
        entry = price
        recent_low = float(df['Low'].iloc[-3:].min())
        sl_atr     = entry - atr * SL_MULT
        sl_struct  = recent_low - atr * 0.2
        sl = round(max(sl_atr, sl_struct), 2)  # tighter of the two
        # ENFORCE MINIMUM SL distance = 1.0x ATR (prevents razor-thin stops
        # that get hit by normal market noise — Yash's observation)
        min_sl_dist = atr * 1.0
        if (entry - sl) < min_sl_dist:
            sl = round(entry - min_sl_dist, 2)
        t1 = round(entry + atr * T1_MULT, 2)
        t2 = round(entry + atr * T2_MULT, 2)
        risk = entry - sl
        reward = t1 - entry
        if risk > 0 and reward / risk < 1.5:
            t1 = round(entry + risk * 1.5, 2)
            reward = t1 - entry
        # ── Level-aware target: cap T1 just below nearest strong resistance ──
        lvl = _nearest_strong_level(df, entry, 'up')
        if lvl and risk > 0:
            capped_t1 = round(lvl['price'] - atr * 0.1, 2)  # just below the wall
            # Only cap if it's nearer than ATR-T1 AND still keeps R:R >= 1.5
            if entry < capped_t1 < t1 and (capped_t1 - entry) / risk >= 1.5:
                t1 = capped_t1
                reward = t1 - entry
                result.target_note = f"T1 capped below {lvl['strength']} resistance {lvl['price']:.1f}"
            # T2 also shouldn't aim past the same wall if it's strong
            if lvl['strength'] == 'strong' and t2 > lvl['price']:
                t2 = round(lvl['price'] - atr * 0.1, 2)
    elif result.signal == 'SHORT':
        entry = price
        recent_high = float(df['High'].iloc[-3:].max())
        sl_atr      = entry + atr * SL_MULT
        sl_struct   = recent_high + atr * 0.2
        sl = round(min(sl_atr, sl_struct), 2)  # tighter
        # ENFORCE MINIMUM SL distance = 1.0x ATR (Yash's noise-protection fix)
        min_sl_dist = atr * 1.0
        if (sl - entry) < min_sl_dist:
            sl = round(entry + min_sl_dist, 2)
        t1 = round(entry - atr * T1_MULT, 2)
        t2 = round(entry - atr * T2_MULT, 2)
        risk = sl - entry
        reward = entry - t1
        if risk > 0 and reward / risk < 1.5:
            t1 = round(entry - risk * 1.5, 2)
            reward = entry - t1
        # ── Level-aware target: cap T1 just above nearest strong support ──
        lvl = _nearest_strong_level(df, entry, 'down')
        if lvl and risk > 0:
            capped_t1 = round(lvl['price'] + atr * 0.1, 2)  # just above the floor
            if entry > capped_t1 > t1 and (entry - capped_t1) / risk >= 1.5:
                t1 = capped_t1
                reward = entry - t1
                result.target_note = f"T1 capped above {lvl['strength']} support {lvl['price']:.1f}"
            if lvl['strength'] == 'strong' and t2 < lvl['price']:
                t2 = round(lvl['price'] + atr * 0.1, 2)
    else:
        entry = price; sl = df['Low'].iloc[-1]; t1 = df['High'].iloc[-1]; t2 = 0
        risk = reward = atr

    result.entry = round(entry, 2)
    result.sl    = round(sl, 2)
    result.t1    = round(t1, 2)
    result.t2    = round(t2, 2)
    result.rr    = round(reward/risk, 2) if risk > 0 else 0
    result.profit_pct = round(reward/entry*100, 2) if entry else 0
    result.risk_pct   = round(risk/entry*100, 2) if entry else 0

    return result


def _nearest_strong_level(df, entry, direction):
    """Find the nearest STRONG support/resistance between entry and the ATR target,
    using swing highs/lows from the recent intraday data + round numbers.
    Returns the level price to cap the target just before, or None if path is clear.

    direction = 'up' (for BUY → look for resistance above)
              = 'down' (for SHORT → look for support below)
    Lightweight: uses only the candles already in `df` — no extra API calls.
    """
    try:
        from levels import compute_levels
        levels = compute_levels(entry, intraday_df=df)
        if direction == 'up':
            cands = [l for l in levels.get('resistances', [])
                     if l['strength'] in ('strong', 'moderate') and l['price'] > entry]
            if cands:
                return min(cands, key=lambda x: x['price'])  # nearest above
        else:
            cands = [l for l in levels.get('supports', [])
                     if l['strength'] in ('strong', 'moderate') and l['price'] < entry]
            if cands:
                return max(cands, key=lambda x: x['price'])  # nearest below
    except Exception:
        pass
    return None



def _to_py(v):
    """Convert any numpy type to native Python for JSON safety."""
    import numpy as np
    if isinstance(v, np.bool_):    return bool(v)
    if isinstance(v, np.integer):  return int(v)
    if isinstance(v, np.floating): return None if np.isnan(v) else float(v)
    if isinstance(v, np.ndarray):  return v.tolist()
    if isinstance(v, float) and v != v: return None  # NaN
    return v

def signal_to_dict(r: SignalResult) -> dict:
    return {
        'symbol': str(r.symbol),
        'signal': str(r.signal),
        'confidence': int(r.confidence),
        'bull_score': float(r.bull_score),
        'bear_score': float(r.bear_score),
        'primary_reason': str(r.primary_reason),
        'has_tier1_pattern': bool(r.has_tier1_pattern),
        'market_condition': str(r.market_condition),
        'adx': float(r.adx),
        'chop': float(r.chop),
        'chop_warning': str(r.chop_warning),
        'target_note': str(r.target_note),
        'entry': float(r.entry), 'sl': float(r.sl),
        't1': float(r.t1),       't2': float(r.t2),
        'rr': float(r.rr),
        'profit_pct': float(r.profit_pct),
        'risk_pct': float(r.risk_pct),
        'atr': float(r.atr),
        'last_price': float(r.last_price),
        'last_time': str(r.last_time),
        'candles_used': int(r.candles_used),
        'data_source': str(r.data_source),
        'is_demo': bool(r.is_demo),
        'patterns': r.patterns,  # already sanitized by patterns_to_dict
        'indicator_signals': [
            {k: (bool(v) if isinstance(v, np.bool_) else v) for k,v in s.items()}
            for s in r.indicator_signals
        ],
        'indicators': {k: _to_py(v) for k, v in r.indicators.items()},
    }
