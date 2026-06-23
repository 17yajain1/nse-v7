"""
levels.py — Support/Resistance Engine (v2.5)

Builds GENUINE support/resistance levels using CONFLUENCE of three methods,
the way experienced intraday traders read a chart:

  1. Pivot points    — classic floor-trader formula (objective, pre-calculated)
  2. Swing highs/lows — where price actually turned (real structure)
  3. Round numbers    — psychological levels (matter a lot for indices)

Strength = how many independent methods agree at the same price:
  🔴 STRONG   — 2+ sources cluster within ~0.15%  (price respects these)
  🟡 MODERATE — a single daily-level source
  ⚪ WEAK     — a single hourly / minor source

IMPORTANT (honest framing): S/R is DESCRIPTIVE, not predictive. It marks WHERE
a reaction is likely, not WHETHER price bounces or breaks. Use it to watch
carefully, not to predict. A strong level still breaks ~40% of the time.
The right use: if price holds the level → possible reversal; if it breaks the
level with volume → momentum in the break direction.
"""

from dataclasses import dataclass, field
from typing import List, Optional
import pandas as pd
import numpy as np


@dataclass
class Level:
    price: float
    kind: str            # 'resistance' | 'support'
    strength: str        # 'strong' | 'moderate' | 'weak'
    sources: List[str] = field(default_factory=list)   # which methods formed it
    score: int = 0       # numeric strength (higher = stronger)
    label: str = ''      # e.g. 'Daily R1', 'Swing High', 'Round 23700'


# ─────────────────────────────────────────────────────
# Method 1: Pivot Points (classic floor-trader)
# ─────────────────────────────────────────────────────

def _pivot_levels(high: float, low: float, close: float, prefix: str = '') -> List[dict]:
    """Classic pivots from the PRIOR period's H/L/C."""
    pp = (high + low + close) / 3
    r1 = 2 * pp - low
    s1 = 2 * pp - high
    r2 = pp + (high - low)
    s2 = pp - (high - low)
    r3 = high + 2 * (pp - low)
    s3 = low - 2 * (high - pp)
    p = prefix + ' ' if prefix else ''
    return [
        {'price': r3, 'kind': 'resistance', 'label': f'{p}R3'},
        {'price': r2, 'kind': 'resistance', 'label': f'{p}R2'},
        {'price': r1, 'kind': 'resistance', 'label': f'{p}R1'},
        {'price': pp, 'kind': 'pivot',      'label': f'{p}Pivot'},
        {'price': s1, 'kind': 'support',    'label': f'{p}S1'},
        {'price': s2, 'kind': 'support',    'label': f'{p}S2'},
        {'price': s3, 'kind': 'support',    'label': f'{p}S3'},
    ]


# ─────────────────────────────────────────────────────
# Method 2: Swing highs / lows (real price structure)
# ─────────────────────────────────────────────────────

def _swing_levels(df: pd.DataFrame, lookback: int = 60, win: int = 3) -> List[dict]:
    """Find recent swing highs/lows — pivots in the price itself.
    A swing high = a candle high greater than `win` candles each side."""
    if df is None or len(df) < (2 * win + 1):
        return []
    seg = df.iloc[-lookback:] if len(df) > lookback else df
    highs = seg['High'].values
    lows  = seg['Low'].values
    out = []
    for i in range(win, len(seg) - win):
        if highs[i] == max(highs[i-win:i+win+1]):
            out.append({'price': float(highs[i]), 'kind': 'resistance', 'label': 'Swing High'})
        if lows[i] == min(lows[i-win:i+win+1]):
            out.append({'price': float(lows[i]), 'kind': 'support', 'label': 'Swing Low'})
    return out


# ─────────────────────────────────────────────────────
# Method 3: Round numbers (psychological)
# ─────────────────────────────────────────────────────

def _round_levels(price: float, kind_hint: str = 'both') -> List[dict]:
    """Nearby round numbers. For an index ~23700, steps of 50/100 matter."""
    if price <= 0:
        return []
    # Choose a sensible round step based on price magnitude
    if price >= 10000:
        step = 100
    elif price >= 1000:
        step = 50
    elif price >= 100:
        step = 10
    else:
        step = 5
    base = round(price / step) * step
    out = []
    for mult in (-2, -1, 0, 1, 2):
        lvl = base + mult * step
        if lvl <= 0:
            continue
        kind = 'resistance' if lvl >= price else 'support'
        out.append({'price': float(lvl), 'kind': kind, 'label': f'Round {int(lvl)}'})
    return out


# ─────────────────────────────────────────────────────
# Confluence engine — cluster nearby levels, score by agreement
# ─────────────────────────────────────────────────────

def _cluster(raw: List[dict], current_price: float, tol_pct: float = 0.0015) -> List[Level]:
    """Merge levels that sit within tol_pct of each other into one,
    scoring strength by how many independent SOURCE TYPES agree."""
    if not raw:
        return []
    # Sort by price
    raw = sorted(raw, key=lambda x: x['price'])
    tol = current_price * tol_pct

    clusters = []
    for lv in raw:
        placed = False
        for cl in clusters:
            if abs(lv['price'] - cl['center']) <= tol:
                cl['members'].append(lv)
                # recompute center as average
                cl['center'] = sum(m['price'] for m in cl['members']) / len(cl['members'])
                placed = True
                break
        if not placed:
            clusters.append({'center': lv['price'], 'members': [lv]})

    levels = []
    for cl in clusters:
        members = cl['members']
        price = round(cl['center'], 2)
        # Source TYPES (pivot / swing / round) that contributed — agreement matters
        source_types = set()
        labels = []
        for m in members:
            lab = m['label']
            labels.append(lab)
            if 'R' in lab or 'S' in lab or 'Pivot' in lab:
                if 'Swing' in lab:
                    source_types.add('swing')
                elif 'Round' in lab:
                    source_types.add('round')
                else:
                    source_types.add('pivot')
            elif 'Swing' in lab:
                source_types.add('swing')
            elif 'Round' in lab:
                source_types.add('round')

        # Is this a daily-derived level? (daily pivots are stronger than hourly)
        has_daily = any('Daily' in m['label'] for m in members)

        # Count how many times a SWING touched this level (repeated tests = real strength)
        swing_touches = sum(1 for m in members if 'Swing' in m['label'])

        n_types = len(source_types)
        # Score: each distinct method + daily weight + touch count
        score = n_types * 10 + (5 if has_daily else 0) + len(members) + swing_touches * 3

        # Strength: multiple methods agree OR a level tested repeatedly = strong
        if n_types >= 2 or swing_touches >= 3:
            strength = 'strong'
        elif has_daily or swing_touches == 2:
            strength = 'moderate'
        else:
            strength = 'weak'

        # Kind: resistance if above price, support if below
        kind = 'resistance' if price >= current_price else 'support'

        # Pick the most descriptive label (prefer daily pivot names)
        daily_lab = next((m['label'] for m in members if 'Daily' in m['label']), None)
        label = daily_lab or labels[0]
        if len(set(labels)) > 1:
            label = ' + '.join(sorted(set(labels))[:3])

        levels.append(Level(
            price=price, kind=kind, strength=strength,
            sources=sorted(source_types), score=score, label=label
        ))

    return levels


# ─────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────

def compute_levels(current_price: float,
                   daily_df: Optional[pd.DataFrame] = None,
                   hourly_df: Optional[pd.DataFrame] = None,
                   intraday_df: Optional[pd.DataFrame] = None) -> dict:
    """
    Build confluence-scored S/R levels.
      daily_df    — daily candles (for daily pivots + daily swings)
      hourly_df   — hourly candles (for hourly pivots + hourly swings)
      intraday_df — 5m candles (optional, for nearer swings)
    Returns dict with sorted resistances, supports, and the nearest of each.
    """
    raw = []

    # Daily pivots (from the most recent COMPLETE prior day)
    if daily_df is not None and len(daily_df) >= 2:
        prev = daily_df.iloc[-2]   # prior day's candle
        for lv in _pivot_levels(float(prev['High']), float(prev['Low']), float(prev['Close']), 'Daily'):
            raw.append(lv)
        # daily swings
        for lv in _swing_levels(daily_df, lookback=30, win=2):
            lv['label'] = 'Daily ' + lv['label']
            raw.append(lv)

    # Hourly pivots (from prior hour) + hourly swings
    if hourly_df is not None and len(hourly_df) >= 2:
        prev = hourly_df.iloc[-2]
        for lv in _pivot_levels(float(prev['High']), float(prev['Low']), float(prev['Close']), 'Hourly'):
            raw.append(lv)
        for lv in _swing_levels(hourly_df, lookback=40, win=2):
            lv['label'] = 'Hourly ' + lv['label']
            raw.append(lv)

    # Intraday swings (nearest-term)
    if intraday_df is not None and len(intraday_df) >= 10:
        for lv in _swing_levels(intraday_df, lookback=60, win=3):
            raw.append(lv)

    # Round numbers
    for lv in _round_levels(current_price):
        raw.append(lv)

    levels = _cluster(raw, current_price)

    resistances = sorted([l for l in levels if l.kind == 'resistance'], key=lambda x: x.price)
    supports    = sorted([l for l in levels if l.kind == 'support'], key=lambda x: -x.price)

    def to_d(l: Level) -> dict:
        dist_pct = abs(l.price - current_price) / current_price * 100 if current_price else 0
        return {
            'price': l.price, 'kind': l.kind, 'strength': l.strength,
            'sources': l.sources, 'score': l.score, 'label': l.label,
            'distance_pct': round(dist_pct, 2),
        }

    res_d = [to_d(l) for l in resistances]
    sup_d = [to_d(l) for l in supports]

    nearest_res = res_d[0] if res_d else None
    nearest_sup = sup_d[0] if sup_d else None

    return {
        'current_price': round(current_price, 2),
        'resistances': res_d,
        'supports': sup_d,
        'nearest_resistance': nearest_res,
        'nearest_support': nearest_sup,
    }


def proximity_alert(current_price: float, levels: dict, near_pct: float = 0.25) -> Optional[dict]:
    """If price is within near_pct% of a STRONG/MODERATE level, return an alert."""
    candidates = []
    for l in (levels.get('resistances', []) + levels.get('supports', [])):
        if l['strength'] == 'weak':
            continue
        if l['distance_pct'] <= near_pct:
            candidates.append(l)
    if not candidates:
        return None
    # Closest first
    candidates.sort(key=lambda x: x['distance_pct'])
    lvl = candidates[0]
    return {
        'level': lvl,
        'message': (f"{'⚠️' if lvl['strength']=='strong' else '🟡'} Price {current_price:.1f} is "
                    f"{lvl['distance_pct']:.2f}% from {lvl['strength'].upper()} "
                    f"{lvl['kind']} {lvl['price']:.1f} ({lvl['label']})")
    }
