"""
market_regime.py — Market Regime Filter (THE BIG PICTURE)

Before trusting ANY individual stock signal, check:
  1. Nifty 50 index trend (the tide) — up / down / sideways
  2. Higher timeframe alignment (15m + 1h) for the stock
  3. Whether the stock signal AGREES or FIGHTS the index

A SHORT signal while Nifty is rising = fighting the tide = high failure rate.
A BUY signal aligned with rising Nifty = riding the tide = higher success.

This is the single biggest filter for intraday reliability.
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Optional, Tuple

# Nifty 50 index instrument key for Upstox
NIFTY_INDEX_KEY = 'NSE_INDEX|Nifty 50'

_regime_cache = {'time': None, 'data': None}
CACHE_SECONDS = 30   # re-check index every 30s (borderline choppy days flip fast)


def _adx_chop(df):
    """Compute ADX + Choppiness for index-level chop detection."""
    try:
        high, low, close = df['High'], df['Low'], df['Close']
        plus_dm  = high.diff(); minus_dm = -low.diff()
        plus_dm[plus_dm < 0] = 0; minus_dm[minus_dm < 0] = 0
        plus_dm[plus_dm < minus_dm] = 0; minus_dm[minus_dm < plus_dm] = 0
        tr = pd.concat([high-low, (high-close.shift()).abs(), (low-close.shift()).abs()], axis=1).max(axis=1)
        atr = tr.ewm(alpha=1/14, adjust=False).mean()
        pdi = 100*(plus_dm.ewm(alpha=1/14,adjust=False).mean()/atr.replace(0,np.nan))
        mdi = 100*(minus_dm.ewm(alpha=1/14,adjust=False).mean()/atr.replace(0,np.nan))
        dx = 100*(pdi-mdi).abs()/(pdi+mdi).replace(0,np.nan)
        adx = float(dx.ewm(alpha=1/14,adjust=False).mean().iloc[-1])
        atr_sum = tr.rolling(14).sum()
        rng = (high.rolling(14).max()-low.rolling(14).min()).replace(0,np.nan)
        chop = float(100*np.log10(atr_sum/rng).iloc[-1]/np.log10(14))
        return adx, chop
    except Exception:
        return 0, 50

def _trend_from_emas(df: pd.DataFrame) -> dict:
    """Determine trend from EMA stack + price position."""
    if len(df) < 50:
        return {'trend': 'unknown', 'strength': 0}

    c = df['Close']
    ema9  = c.ewm(span=9, adjust=False).mean().iloc[-1]
    ema21 = c.ewm(span=21, adjust=False).mean().iloc[-1]
    ema50 = c.ewm(span=50, adjust=False).mean().iloc[-1]
    price = c.iloc[-1]

    # Momentum: last 10 candles vs prior 10
    recent = c.iloc[-10:].mean()
    prior  = c.iloc[-20:-10].mean()
    momentum = (recent - prior) / prior * 100 if prior else 0

    # Perfect bull stack
    if ema9 > ema21 > ema50 and price > ema9:
        strength = min(100, 60 + abs(momentum) * 10)
        return {'trend': 'up', 'strength': round(strength), 'momentum': round(momentum, 2),
                'ema9': round(ema9, 1), 'ema21': round(ema21, 1), 'ema50': round(ema50, 1),
                'price': round(price, 1)}
    # Perfect bear stack
    elif ema9 < ema21 < ema50 and price < ema9:
        strength = min(100, 60 + abs(momentum) * 10)
        return {'trend': 'down', 'strength': round(strength), 'momentum': round(momentum, 2),
                'ema9': round(ema9, 1), 'ema21': round(ema21, 1), 'ema50': round(ema50, 1),
                'price': round(price, 1)}
    # Partial bull
    elif price > ema21 and ema9 > ema21:
        return {'trend': 'up', 'strength': 40, 'momentum': round(momentum, 2),
                'ema9': round(ema9, 1), 'ema21': round(ema21, 1), 'ema50': round(ema50, 1),
                'price': round(price, 1)}
    # Partial bear
    elif price < ema21 and ema9 < ema21:
        return {'trend': 'down', 'strength': 40, 'momentum': round(momentum, 2),
                'ema9': round(ema9, 1), 'ema21': round(ema21, 1), 'ema50': round(ema50, 1),
                'price': round(price, 1)}
    else:
        return {'trend': 'sideways', 'strength': 20, 'momentum': round(momentum, 2),
                'ema9': round(ema9, 1), 'ema21': round(ema21, 1), 'ema50': round(ema50, 1),
                'price': round(price, 1)}


def get_market_regime(get_candles_fn, force: bool = False) -> dict:
    """
    Analyze the Nifty 50 index to determine market regime.
    Cached for 30 seconds to avoid hammering the API.
    """
    now = datetime.now()
    if (not force and _regime_cache['time'] and
            (now - _regime_cache['time']).total_seconds() < CACHE_SECONDS):
        return _regime_cache['data']

    try:
        # Fetch Nifty 50 index 5-min candles
        df, source = get_candles_fn('NIFTY', '5m')

        # If symbol resolution fails, try direct index key via a special path
        if df is None or len(df) < 50:
            # Fallback: use a large-cap proxy (RELIANCE often tracks Nifty)
            df, source = get_candles_fn('RELIANCE', '5m')
            proxy = True
        else:
            proxy = False

        if df is None or len(df) < 30:
            result = {'available': False, 'trend': 'unknown',
                      'message': 'Could not fetch index data'}
            _regime_cache.update({'time': now, 'data': result})
            return result

        regime_5m = _trend_from_emas(df)

        # Build 15m by resampling 5m
        regime_15m = {'trend': 'unknown', 'strength': 0}
        try:
            df15 = df.resample('15min').agg({
                'Open': 'first', 'High': 'max', 'Low': 'min',
                'Close': 'last', 'Volume': 'sum'}).dropna()
            if len(df15) >= 20:
                regime_15m = _trend_from_emas(df15)
        except Exception:
            pass

        # Overall regime = combine 5m + 15m
        trends = [regime_5m['trend'], regime_15m['trend']]
        if trends.count('up') >= 1 and 'down' not in trends:
            overall = 'up'
        elif trends.count('down') >= 1 and 'up' not in trends:
            overall = 'down'
        else:
            overall = 'sideways'

        avg_strength = (regime_5m['strength'] + regime_15m['strength']) / 2

        # Compute ADX + Choppiness on the index
        adx, chop = _adx_chop(df)
        if adx >= 25 and chop < 45:
            condition = 'trending'
        elif adx < 20 or chop > 61:
            condition = 'choppy'
        else:
            condition = 'weak'

        result = {
            'available': True,
            'proxy': proxy,
            'trend': overall,
            'strength': round(avg_strength),
            'regime_5m': regime_5m,
            'regime_15m': regime_15m,
            'adx': round(adx, 1),
            'chop': round(chop, 1),
            'condition': condition,
            'source': source,
            'checked_at': now.strftime('%H:%M:%S'),
            'summary': _regime_summary(overall, avg_strength),
            'chop_summary': _chop_summary(condition, adx, chop),
        }
        _regime_cache.update({'time': now, 'data': result})
        return result

    except Exception as e:
        result = {'available': False, 'trend': 'unknown', 'message': str(e)[:100]}
        _regime_cache.update({'time': now, 'data': result})
        return result


def _chop_summary(condition: str, adx: float, chop: float) -> str:
    if condition == 'trending':
        return f'🟢 TRENDING (ADX {adx:.0f}) — clean trend, good for trading'
    elif condition == 'choppy':
        return f'🔴 CHOPPY (ADX {adx:.0f}, Chop {chop:.0f}) — DO NOT trade breakouts, they fail here'
    else:
        return f'🟡 WEAK TREND (ADX {adx:.0f}) — be selective, only strongest setups'

def _regime_summary(trend: str, strength: float) -> str:
    if trend == 'up' and strength >= 50:
        return '📈 Nifty trending UP strongly — favor BUY signals, avoid SHORTs'
    elif trend == 'up':
        return '📈 Nifty mildly UP — BUYs preferred, SHORTs risky'
    elif trend == 'down' and strength >= 50:
        return '📉 Nifty trending DOWN strongly — favor SHORT signals, avoid BUYs'
    elif trend == 'down':
        return '📉 Nifty mildly DOWN — SHORTs preferred, BUYs risky'
    else:
        return '➡️ Nifty SIDEWAYS — choppy, no clear edge, trade only strongest setups'


def apply_regime_filter(signal: str, confidence: int, regime: dict) -> dict:
    """
    Adjust a stock signal based on market regime alignment.

    Returns:
      - aligned: bool (does signal agree with index?)
      - adjusted_confidence: int (penalized if fighting the tide)
      - warning: str (if fighting the tide)
      - recommendation: str
    """
    if not regime.get('available') or signal == 'WAIT':
        return {'aligned': None, 'adjusted_confidence': confidence,
                'warning': '', 'recommendation': '', 'regime_trend': regime.get('trend', 'unknown')}

    trend = regime['trend']
    strength = regime.get('strength', 0)

    # Determine alignment
    aligned = None
    warning = ''
    recommendation = ''
    adjusted = confidence

    if signal == 'BUY':
        if trend == 'up':
            aligned = True
            adjusted = min(99, confidence + 5)  # bonus for riding the tide
            recommendation = '✅ ALIGNED: BUY with rising Nifty — favorable conditions'
        elif trend == 'down':
            aligned = False
            penalty = 20 if strength >= 50 else 12
            adjusted = max(0, confidence - penalty)
            warning = f'⚠️ FIGHTING THE TIDE: BUY signal but Nifty is DOWN (strength {strength}). High failure risk.'
            recommendation = '🚫 Consider SKIPPING — buying into a falling market'
        else:
            aligned = None
            adjusted = max(0, confidence - 5)
            recommendation = '➡️ Nifty sideways — proceed with caution, smaller size'

    elif signal == 'SHORT':
        if trend == 'down':
            aligned = True
            adjusted = min(99, confidence + 5)
            recommendation = '✅ ALIGNED: SHORT with falling Nifty — favorable conditions'
        elif trend == 'up':
            aligned = False
            penalty = 20 if strength >= 50 else 12
            adjusted = max(0, confidence - penalty)
            warning = f'⚠️ FIGHTING THE TIDE: SHORT signal but Nifty is UP (strength {strength}). High failure risk.'
            recommendation = '🚫 Consider SKIPPING — shorting into a rising market'
        else:
            aligned = None
            adjusted = max(0, confidence - 5)
            recommendation = '➡️ Nifty sideways — proceed with caution, smaller size'

    return {
        'aligned': aligned,
        'adjusted_confidence': adjusted,
        'original_confidence': confidence,
        'warning': warning,
        'recommendation': recommendation,
        'regime_trend': trend,
        'regime_strength': strength,
    }
