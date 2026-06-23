"""
patterns.py — Expert Chart Pattern Detection
Based on Fidelity/Kirkpatrick research + real trading expertise

TIER SYSTEM (indicators are SECONDARY — patterns PRIMARY):
  TIER 1 (score 35-45): Head & Shoulders, Engulfing, Morning/Evening Star,
                         Three Soldiers/Crows, PDH/PDL Breakout
                         → Trade on pattern alone with volume confirmation

  TIER 2 (score 22-32): Double Top/Bottom, Marubozu, Piercing/Dark Cloud,
                         Cup & Handle, Rectangle/Triangle Breakout
                         → Use with 1+ indicator confirmation

  TIER 3 (score 0-20):  Hammer, Shooting Star, Doji, Harami, Flag/Pennant,
                         Inside Bar, NR4
                         → Confirmation only — never trade on these alone
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import List, Optional

@dataclass
class Pattern:
    name: str
    type: str           # 'bull' | 'bear' | 'neutral'
    tier: int           # 1=high, 2=medium, 3=confirmation
    score: float        # contribution to bull/bear score
    confidence: int     # 0-100
    detail: str         # explanation
    entry_trigger: str  # what confirms entry
    target_method: str  # how to calculate target
    requires_volume: bool = False
    confirmed: bool = False  # breakout already confirmed

# helpers
def _body(c):   return abs(c.Close - c.Open)
def _rng(c):    return max(c.High - c.Low, 0.001)
def _uw(c):     return c.High - max(c.Open, c.Close)
def _lw(c):     return min(c.Open, c.Close) - c.Low
def _br(c):     return _body(c) / _rng(c)
def _bull(c):   return c.Close > c.Open
def _bear(c):   return c.Close < c.Open
def _trend_up(df, n=10): 
    return df['Close'].iloc[-n:].mean() > df['Close'].iloc[-n*2:-n].mean() if len(df) >= n*2 else True
def _trend_dn(df, n=10):
    return df['Close'].iloc[-n:].mean() < df['Close'].iloc[-n*2:-n].mean() if len(df) >= n*2 else True


# ──────────────────────────── TIER 1 ────────────────────────────

def _pdh_pdl(df):
    if len(df) < 15: return None
    today = df.index[-1].date() if hasattr(df.index[-1], 'date') else None
    if not today: return None
    yest = df[df.index.date < today]
    if len(yest) < 5: return None
    pdh, pdl = yest['High'].max(), yest['Low'].min()
    c, p = df.iloc[-1], df.iloc[-2]
    atr_est = (df['High'] - df['Low']).rolling(14).mean().iloc[-1]

    if c.Close > pdh and p.Close <= pdh:
        # Target = 50% of day range, but capped at 3×ATR so it stays realistic intraday
        raw_t1 = pdh + (pdh - pdl) * 0.5
        capped  = c.Close + 3 * atr_est if atr_est and not np.isnan(atr_est) else raw_t1
        t1 = min(raw_t1, capped)
        return Pattern('PDH Breakout 🚀', 'bull', 1, 45, 87,
            f'Price {c.Close:.1f} broke ABOVE Prev Day High {pdh:.1f}. '
            f'KEY LEVEL — institutional stop hunts complete, momentum players entering. '
            f'One of the HIGHEST probability intraday signals.',
            f'Entry NOW. SL below PDH ({pdh:.1f}). Volume must be 1.5x+',
            f'T1 = {t1:.1f} (capped at 3×ATR for intraday). T2 = PDH + full day range',
            requires_volume=True, confirmed=True)

    if c.Close < pdl and p.Close >= pdl:
        raw_t1 = pdl - (pdh - pdl) * 0.5
        capped  = c.Close - 3 * atr_est if atr_est and not np.isnan(atr_est) else raw_t1
        t1 = max(raw_t1, capped)
        return Pattern('PDL Breakdown 📉', 'bear', 1, 45, 87,
            f'Price {c.Close:.1f} broke BELOW Prev Day Low {pdl:.1f}. '
            f'KEY LEVEL BREAKDOWN — stop losses triggered, short sellers piling in.',
            f'Short NOW. SL above PDL ({pdl:.1f}). Volume must be 1.5x+',
            f'T1 = {t1:.1f} (capped at 3×ATR for intraday). T2 = PDL - full day range',
            requires_volume=True, confirmed=True)
    return None


def _head_shoulders(df):
    if len(df) < 30: return None
    seg = df.iloc[-35:]['Close'].values
    # find peaks
    peaks = [(i, seg[i]) for i in range(3, len(seg)-3)
             if seg[i] == max(seg[i-3:i+4])]
    troughs = [(i, seg[i]) for i in range(3, len(seg)-3)
               if seg[i] == min(seg[i-3:i+4])]

    if len(peaks) >= 3:
        p1,p2,p3 = peaks[-3],peaks[-2],peaks[-1]
        if (p2[1] > p1[1] and p2[1] > p3[1] and
            abs(p1[1]-p3[1])/p1[1] < 0.025):
            # Real neckline = average of the two troughs BETWEEN the peaks
            # (left trough: between p1 and p2; right trough: between p2 and p3).
            lo, hi = p1[0], p3[0]
            mid_troughs = [t[1] for t in troughs if lo < t[0] < hi]
            if mid_troughs:
                nk = sum(mid_troughs) / len(mid_troughs)
            else:
                # Fallback: lowest close between the shoulders
                nk = float(seg[lo:hi+1].min())
            tgt = nk - (p2[1]-nk)
            cur = seg[-1]
            conf = 85 if cur < nk else 72   # confirmed only once price breaks neckline
            return Pattern('Head & Shoulders Top 📊', 'bear', 1, 42, conf,
                f'TIER 1 — LOWEST failure rate of all patterns (Kirkpatrick). '
                f'Three peaks: L.Shoulder({p1[1]:.1f}) < Head({p2[1]:.1f}) > R.Shoulder({p3[1]:.1f}). '
                f'Neckline ~{nk:.1f} (trough between peaks). Pattern completes on neckline break.',
                f'Short on neckline break below {nk:.1f} with volume',
                f'Target = {tgt:.1f} (head-to-neckline distance projected down)',
                requires_volume=True, confirmed=cur<nk)

    if len(troughs) >= 3:
        t1,t2,t3 = troughs[-3],troughs[-2],troughs[-1]
        if (t2[1] < t1[1] and t2[1] < t3[1] and
            abs(t1[1]-t3[1])/t1[1] < 0.025):
            # Real neckline = average of the two peaks BETWEEN the troughs
            lo, hi = t1[0], t3[0]
            mid_peaks = [p[1] for p in peaks if lo < p[0] < hi]
            if mid_peaks:
                nk = sum(mid_peaks) / len(mid_peaks)
            else:
                nk = float(seg[lo:hi+1].max())
            tgt = nk + (nk-t2[1])
            cur = seg[-1]
            conf = 80 if cur > nk else 68
            return Pattern('Inverse Head & Shoulders 📊', 'bull', 1, 38, conf,
                f'TIER 1 — Powerful bottom reversal. '
                f'Three troughs: L.Sh({t1[1]:.1f}) > Head({t2[1]:.1f}) < R.Sh({t3[1]:.1f}). '
                f'Neckline ~{nk:.1f} (peak between troughs).',
                f'Buy on neckline breakout above {nk:.1f}',
                f'Target = {tgt:.1f}',
                requires_volume=True, confirmed=cur>nk)
    return None


def _engulfing(df):
    if len(df) < 8: return None
    c, p = df.iloc[-1], df.iloc[-2]
    dn = _trend_dn(df); up = _trend_up(df)

    if (_bull(c) and _bear(p) and
        c.Open <= p.Close and c.Close >= p.Open and
        _body(c) > _body(p)*1.05):
        score = 40 if dn else 24
        conf  = 82 if dn else 60
        return Pattern('Bullish Engulfing 🟢', 'bull', 1, score, conf,
            f'TIER 1 — Green body FULLY engulfs previous red. '
            f'{"After downtrend = STRONGEST setup (best performance per research)." if dn else "In uptrend = continuation, weaker signal."} '
            f'Bulls completely overpowered bears.',
            'Buy above engulfing high. Confirm next candle.',
            'T1 = 1.5x pattern height from close', requires_volume=True)

    if (_bear(c) and _bull(p) and
        c.Open >= p.Close and c.Close <= p.Open and
        _body(c) > _body(p)*1.05):
        score = 40 if up else 24
        conf  = 82 if up else 60
        return Pattern('Bearish Engulfing 🔴', 'bear', 1, score, conf,
            f'TIER 1 — Red body FULLY engulfs previous green. '
            f'{"After uptrend = STRONGEST setup." if up else "In downtrend = continuation."} '
            f'Bears completely overpowered bulls.',
            'Short below engulfing low.',
            'T1 = 1.5x pattern height subtracted from close', requires_volume=True)
    return None


def _morning_evening_star(df):
    if len(df) < 6: return None
    c, mid, prev = df.iloc[-1], df.iloc[-2], df.iloc[-3]
    small_mid = _br(mid) < 0.35

    if (_bear(prev) and small_mid and _bull(c) and
        c.Close > (prev.Open+prev.Close)/2 and _body(prev) > _body(c)*0.4):
        gap = prev.Close > mid.Open
        return Pattern('Morning Star ⭐', 'bull', 1, 42, 85 if gap else 72,
            f'TIER 1 — POWERFUL 3-candle bottom reversal. '
            f'Red({prev.Close:.1f}) → Star({mid.Close:.1f}) → Green({c.Close:.1f}). '
            f'{"Gaps present = HIGHEST quality." if gap else "No gap — still very strong."} '
            f'Complete trend exhaustion signal.',
            'Buy confirmed. Entry at open of next candle.',
            'Measure full 3-candle height, add to close')

    if (_bull(prev) and small_mid and _bear(c) and
        c.Close < (prev.Open+prev.Close)/2 and _body(prev) > _body(c)*0.4):
        gap = prev.Close < mid.Open
        return Pattern('Evening Star ⭐', 'bear', 1, 42, 85 if gap else 72,
            f'TIER 1 — POWERFUL 3-candle top reversal. '
            f'Green({prev.Close:.1f}) → Star({mid.Close:.1f}) → Red({c.Close:.1f}). '
            f'{"Gaps present = highest quality." if gap else "No gap — still very strong."} '
            f'Bulls completely exhausted.',
            'Short at open of next candle.',
            'Measure full 3-candle height, subtract from close')
    return None


def _three_soldiers_crows(df):
    if len(df) < 5: return None
    a, b, c = df.iloc[-3], df.iloc[-2], df.iloc[-1]

    if (all(_bull(x) for x in [a,b,c]) and
        c.Close > b.Close > a.Close and
        all(_br(x) > 0.55 for x in [a,b,c])):
        return Pattern('Three White Soldiers 🪖', 'bull', 1, 40, 82,
            'TIER 1 — Three consecutive strong bullish candles, each closing higher. '
            'Sustained institutional accumulation. One of the most reliable bullish signals.',
            'Buy on close or pullback to EMA9.',
            'Pattern height × 2 added to last close')

    if (all(_bear(x) for x in [a,b,c]) and
        c.Close < b.Close < a.Close and
        all(_br(x) > 0.55 for x in [a,b,c])):
        return Pattern('Three Black Crows 🐦', 'bear', 1, 40, 82,
            'TIER 1 — Three consecutive strong bearish candles, each closing lower. '
            'Sustained institutional distribution. One of the most reliable bearish signals.',
            'Short on next open or bounce to EMA9.',
            'Pattern height × 2 subtracted from last close')
    return None


# ──────────────────────────── TIER 2 ────────────────────────────

def _double_top_bottom(df):
    if len(df) < 20: return None
    w = min(len(df), 35)
    seg = df.iloc[-w:]
    closes = seg['Close'].values
    peaks, troughs = [], []
    for i in range(4, len(closes)-4):
        if closes[i] == max(closes[i-4:i+5]): peaks.append((i, closes[i]))
        if closes[i] == min(closes[i-4:i+5]): troughs.append((i, closes[i]))

    cur = df.iloc[-1].Close

    if len(peaks) >= 2:
        p1, p2 = peaks[-2], peaks[-1]
        if (abs(p1[1]-p2[1])/p1[1] < 0.022 and p2[0]-p1[0] >= 6 and
            cur < min(p1[1],p2[1])*0.995):
            nk = closes[p1[0]:p2[0]].min()
            h  = max(p1[1],p2[1]) - nk
            tgt = nk - h
            return Pattern('Double Top 🔝', 'bear', 2, 30, 72,
                f'TIER 2 — Two peaks at ~{p1[1]:.1f} & {p2[1]:.1f} (within 2.2%). '
                f'Classic reversal. Neckline ~{nk:.1f}. '
                f'Per research: confirm with volume spike on breakdown.',
                f'Short on neckline break below {nk:.1f}',
                f'Target: {tgt:.1f} (height {h:.1f} projected down)',
                requires_volume=True)

    if len(troughs) >= 2:
        t1, t2 = troughs[-2], troughs[-1]
        if (abs(t1[1]-t2[1])/t1[1] < 0.022 and t2[0]-t1[0] >= 6 and
            cur > max(t1[1],t2[1])*1.005):
            nk = closes[t1[0]:t2[0]].max()
            h  = nk - min(t1[1],t2[1])
            tgt = nk + h
            return Pattern('Double Bottom 📉→📈', 'bull', 2, 30, 72,
                f'TIER 2 — Two troughs at ~{t1[1]:.1f} & {t2[1]:.1f} (within 2.2%). '
                f'Best after sustained decline per research. Neckline ~{nk:.1f}.',
                f'Buy on break above {nk:.1f}',
                f'Target: {tgt:.1f} (height {h:.1f} projected up)',
                requires_volume=True)
    return None


def _marubozu(df):
    if len(df) < 2: return None
    c = df.iloc[-1]
    br = _br(c)
    if br > 0.88:
        if _bull(c):
            return Pattern('Bullish Marubozu 💪', 'bull', 2, 28, 73,
                f'TIER 2 — Full green body ({br:.0%} body/range ratio). '
                f'Open≈Low, Close≈High. ZERO hesitation from bulls. '
                f'Pure buying pressure — strong continuation expected.',
                'Buy on next open or pullback to candle open.',
                'ATR × 2 from close')
        else:
            return Pattern('Bearish Marubozu 💀', 'bear', 2, 28, 73,
                f'TIER 2 — Full red body ({br:.0%} body/range ratio). '
                f'Open≈High, Close≈Low. ZERO hesitation from bears. '
                f'Pure selling pressure — strong decline expected.',
                'Short on next open or bounce to candle open.',
                'ATR × 2 subtracted from close')
    return None


def _piercing_dark_cloud(df):
    if len(df) < 4: return None
    c, p = df.iloc[-1], df.iloc[-2]
    mid = (p.Open + p.Close) / 2

    if (_bear(p) and _bull(c) and c.Open < p.Close and
        c.Close > mid and c.Close < p.Open):
        pen = (c.Close-p.Close)/(p.Open-p.Close) if p.Open != p.Close else 0
        return Pattern('Piercing Line 🔔', 'bull', 2, 25, 66,
            f'TIER 2 — Green opens below prev red close, closes {pen:.0%} into red body. '
            f'Higher penetration = stronger signal. Upward reversal expected.',
            'Buy above piercing candle high.', 'Target = prev red candle open')

    if (_bull(p) and _bear(c) and c.Open > p.Close and
        c.Close < mid and c.Close > p.Open):
        pen = (p.Close-c.Close)/(p.Close-p.Open) if p.Close != p.Open else 0
        return Pattern('Dark Cloud Cover ☁️', 'bear', 2, 25, 66,
            f'TIER 2 — Red opens above prev green close, penetrates {pen:.0%} into green body. '
            f'Sells into strength. Downward reversal expected.',
            'Short below dark cloud candle low.', 'Target = prev green candle open')
    return None


def _rectangle_triangle(df):
    if len(df) < 20: return None
    seg = df.iloc[-20:]
    res = float(seg['High'].quantile(0.85))
    sup = float(seg['Low'].quantile(0.15))
    rng_pct = (res - sup) / sup if sup else 0
    c, p = df.iloc[-1], df.iloc[-2]

    if rng_pct < 0.07:  # Rectangle
        if c.Close > res and p.Close <= res:
            tgt = res + (res - sup)
            return Pattern('Rectangle Breakout ↗', 'bull', 2, 28, 70,
                f'TIER 2 — Breaking out of {rng_pct:.1%} tight range. '
                f'Per Kirkpatrick: upward rectangle breakout = BEST performance of rectangle patterns. '
                f'Watch for throwback to resistance (now support ~{res:.1f}).',
                f'Buy on break above {res:.1f}.',
                f'Range height ({res-sup:.1f}) + breakout. Target: {tgt:.1f}',
                requires_volume=True)
        if c.Close < sup and p.Close >= sup:
            tgt = sup - (res - sup)
            return Pattern('Rectangle Breakdown ↘', 'bear', 2, 22, 62,
                f'TIER 2 — Breaking DOWN from {rng_pct:.1%} range. '
                f'Per research: downward breakouts have higher failure rate — confirm volume.',
                f'Short below {sup:.1f}.',
                f'Target: {tgt:.1f}', requires_volume=True)

    # Symmetrical Triangle
    highs = seg['High'].values; lows = seg['Low'].values; n = len(highs)
    h_slope = (highs[-1]-highs[0])/n; l_slope = (lows[-1]-lows[0])/n
    if h_slope < 0 and l_slope > 0:
        h0 = highs[0]-lows[0]
        if c.Close > highs[-1]*1.002:
            return Pattern('Symmetrical Triangle ▲ Breakout', 'bull', 2, 28, 68,
                f'TIER 2 — Converging highs + rising lows = symmetrical triangle. '
                f'Upward breakout. Per Kirkpatrick: ABOVE AVERAGE performance on upside break. '
                f'Many false breakouts — confirm volume.',
                'Buy on confirmed breakout.', f'Initial height ({h0:.1f}) added to breakout')
        if c.Close < lows[-1]*0.998:
            return Pattern('Symmetrical Triangle ▼ Breakdown', 'bear', 2, 24, 62,
                f'TIER 2 — Symmetrical triangle downward breakout. '
                f'Per research: many false breakouts — volume confirmation essential.',
                'Short on confirmed breakdown.', f'Initial height ({h0:.1f}) subtracted from breakdown')
    return None


def _cup_handle(df):
    if len(df) < 40: return None
    seg = df.iloc[-40:]
    c = seg['Close'].values
    cup_l = float(seg['High'].iloc[:15].max())
    cup_b = float(seg['Low'].iloc[5:30].min())
    cup_r = float(seg['High'].iloc[20:35].max())
    depth = (cup_l - cup_b) / cup_l if cup_l else 0
    # Intraday cups are shallow. A 35%-deep "cup" on 5-min is a crash, not a cup.
    # Cap depth at 3%–12% so only genuine intraday rounded bottoms qualify.
    if (0.03 < depth < 0.12 and cup_r > cup_l*0.94 and
        df['Close'].iloc[-1] > cup_r*0.99):
        tgt = cup_r + (cup_r - cup_b)
        return Pattern('Cup & Handle ☕', 'bull', 2, 26, 65,
            f'TIER 2 — Rounded bottom ({depth:.0%} depth). Right lip ~{cup_r:.1f}. '
            f'Per research: average performance for bottom patterns. Often followed by throwback.',
            f'Buy on close above cup lip {cup_r:.1f}.',
            f'Add cup depth ({cup_r-cup_b:.1f}) to lip. Target: {tgt:.1f}')
    return None


# ──────────────────────────── TIER 3 ────────────────────────────

def _hammer_star(df):
    if len(df) < 3: return None
    c = df.iloc[-1]
    lw, uw, b = _lw(c), _uw(c), _body(c)

    if lw > b*2 and uw < b*0.4:
        return Pattern('Hammer 🔨', 'bull', 3, 12, 50,
            f'TIER 3 — Long lower shadow. '
            f'⚠️ BELOW AVERAGE standalone (Kirkpatrick). '
            f'Useful only as CONFIRMATION of Tier 1/2 bullish signal.',
            'Only enter if Tier 1/2 pattern also present.',
            'Next resistance level')

    if uw > b*2 and lw < b*0.4:
        return Pattern('Shooting Star ⭐', 'bear', 3, 14, 52,
            f'TIER 3 — Long upper wick. '
            f'Average standalone performance. '
            f'MUCH stronger if at resistance or after H&S right shoulder.',
            'Confirm with next bearish candle before shorting.',
            'Next support level')

    if lw > b*2 and _bear(c):
        return Pattern('Hanging Man ⚠️', 'bear', 3, 8, 40,
            f'TIER 3 — Hammer at top. '
            f'⚠️ BELOW AVERAGE, random breakout direction (Kirkpatrick). '
            f'DO NOT trade alone — use only as additional confirmation.',
            'Only valid with Tier 1 bearish confirmation.',
            'Next support level')
    return None


def _doji_harami(df):
    if len(df) < 3: return None
    c, p = df.iloc[-1], df.iloc[-2]

    if _br(c) < 0.08:
        return Pattern('Doji ➕', 'neutral', 3, 0, 38,
            f'TIER 3 — Open ≈ Close = indecision. '
            f'⚠️ Per Kirkpatrick: RANDOM breakout direction. Do NOT trade alone. '
            f'Watch next candle for direction.',
            f'Wait for next candle break above {c.High:.1f} or below {c.Low:.1f}.',
            'Direction unclear')

    if (_body(c) < _body(p)*0.5 and
        max(c.Open,c.Close) < max(p.Open,p.Close) and
        min(c.Open,c.Close) > min(p.Open,p.Close)):
        return Pattern('Harami 📦', 'neutral', 3, 0, 36,
            f'TIER 3 — Small body inside large prev candle. '
            f'⚠️ Per research: can break EITHER WAY — not a reliable reversal. '
            f'Confirm before any trade.',
            f'Wait for breakout above {max(c.Open,c.Close):.1f} or below {min(c.Open,c.Close):.1f}.',
            'Direction unclear')
    return None


def _flag_pennant(df):
    if len(df) < 15: return None
    pole = df.iloc[-13:-7]; flag = df.iloc[-7:]
    pole_move = (pole['Close'].iloc[-1]-pole['Close'].iloc[0])/pole['Close'].iloc[0]

    if abs(pole_move) > 0.012:
        if flag['Close'].std() < pole['Close'].std()*0.6:
            if pole_move > 0:
                return Pattern('Bull Flag 🚩', 'bull', 3, 20, 62,
                    f'TIER 3 — Sharp {pole_move:.1%} flagpole + consolidation. '
                    f'Good ONLY because of the flagpole. Confirm on breakout with volume.',
                    'Buy on breakout above flag resistance.',
                    f'Flagpole height ({abs(pole_move):.1%}) added to breakout')
            else:
                return Pattern('Bear Flag 🚩', 'bear', 3, 20, 62,
                    f'TIER 3 — Sharp {pole_move:.1%} decline + consolidation = bear flag. '
                    f'Breakdown often equals flagpole.',
                    'Short on breakdown below flag support.',
                    f'Flagpole ({abs(pole_move):.1%}) subtracted from breakdown')
    return None


def _inside_nr(df):
    if len(df) < 5: return None
    c, p = df.iloc[-1], df.iloc[-2]

    if c.High <= p.High and c.Low >= p.Low:
        return Pattern('Inside Bar 📊', 'neutral', 3, 0, 44,
            f'TIER 3 — Current bar inside prev bar. Volatility compression = breakout coming. '
            f'Direction unknown — wait for break.',
            f'Buy stop {p.High:.1f} | Short stop {p.Low:.1f}',
            'ATR × 1.5 from breakout')

    rngs = [df.iloc[i].High-df.iloc[i].Low for i in range(-4,0)]
    if len(rngs)==4 and rngs[-1] == min(rngs):
        return Pattern('Narrow Range NR4 📏', 'neutral', 3, 0, 44,
            f'TIER 3 — Narrowest range of last 4 bars. '
            f'Per Kirkpatrick: new trends begin from LOW volatility. '
            f'Breakout imminent — direction unknown.',
            f'Buy stop {c.High:.1f} | Short stop {c.Low:.1f}',
            'ATR × 2 from breakout')
    return None


# ──────────────────────────── MASTER SCANNER ────────────────────────────

def detect_patterns(df: pd.DataFrame) -> List[Pattern]:
    """Run all pattern detectors, return sorted by tier then score."""
    results = []
    for fn in [
        # Tier 1 first
        _pdh_pdl, _head_shoulders, _engulfing,
        _morning_evening_star, _three_soldiers_crows,
        # Tier 2
        _double_top_bottom, _marubozu, _piercing_dark_cloud,
        _rectangle_triangle, _cup_handle,
        # Tier 3
        _hammer_star, _doji_harami, _flag_pennant, _inside_nr,
    ]:
        try:
            r = fn(df)
            if r: results.append(r)
        except: pass
    results.sort(key=lambda x: (x.tier, -x.score))
    return results

def patterns_to_dict(patterns: List[Pattern]) -> list:
    tier_labels = {1:'🔴 HIGH RELIABILITY', 2:'🟡 GOOD RELIABILITY', 3:'⚪ CONFIRMATION ONLY'}
    return [{
        'name': str(p.name), 'type': str(p.type), 'tier': int(p.tier),
        'tier_label': tier_labels[p.tier],
        'score': float(p.score), 'confidence': int(p.confidence),
        'detail': str(p.detail), 'entry_trigger': str(p.entry_trigger),
        'target_method': str(p.target_method),
        'requires_volume': bool(p.requires_volume),
        'confirmed': bool(p.confirmed),  # force Python bool, not numpy bool
    } for p in patterns]
