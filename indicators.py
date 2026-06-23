"""
indicators.py — Technical Indicator Engine
Computes all indicators used in signal scoring.
"""
import numpy as np
import pandas as pd
from dataclasses import dataclass

@dataclass
class IndicatorSet:
    # EMAs
    ema9: float = 0; ema21: float = 0; ema50: float = 0; ema200: float = 0
    # VWAP
    vwap: float = 0
    # RSI
    rsi: float = 50
    # MACD
    macd: float = 0; macd_signal: float = 0; macd_hist: float = 0
    # Bollinger Bands
    bb_upper: float = 0; bb_mid: float = 0; bb_lower: float = 0; bb_width: float = 0
    # Stochastic
    stoch_k: float = 50; stoch_d: float = 50
    # ATR
    atr: float = 0
    # Supertrend
    st_trend: int = 0; st_val: float = 0
    # Volume
    vol_ratio: float = 1.0; vol_avg10: float = 0
    # OBV
    obv_slope: float = 0
    # Price levels
    pdh: float = 0; pdl: float = 0
    # Momentum
    momentum_5: float = 0; momentum_10: float = 0
    # ADX (trend strength) + Choppiness
    adx: float = 0; chop: float = 50
    market_condition: str = 'unknown'   # trending / weak / choppy
    # Current price
    price: float = 0

def _ema(s: pd.Series, p: int) -> pd.Series:
    return s.ewm(span=p, adjust=False).mean()

def _rsi(s: pd.Series, p: int = 14) -> pd.Series:
    d = s.diff()
    g = d.clip(lower=0).rolling(p).mean()
    l = (-d.clip(upper=0)).rolling(p).mean()
    rs = g / l.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def _macd(s: pd.Series):
    e12 = _ema(s, 12); e26 = _ema(s, 26)
    line = e12 - e26; sig = _ema(line, 9)
    return line, sig, line - sig

def _bb(s: pd.Series, p=20, std=2.0):
    mid = s.rolling(p).mean(); sigma = s.rolling(p).std()
    return mid + std*sigma, mid, mid - std*sigma

def _vwap(df: pd.DataFrame) -> pd.Series:
    tp = (df['High'] + df['Low'] + df['Close']) / 3
    return (tp * df['Volume']).cumsum() / df['Volume'].cumsum().replace(0, np.nan)

def _atr(df: pd.DataFrame, p=14) -> pd.Series:
    hl = df['High'] - df['Low']
    hc = (df['High'] - df['Close'].shift()).abs()
    lc = (df['Low']  - df['Close'].shift()).abs()
    tr = pd.concat([hl, hc, lc], axis=1).max(axis=1)
    return tr.ewm(span=p, adjust=False).mean()

def _supertrend(df: pd.DataFrame, p=10, mult=3.0):
    atr_val = _atr(df, p)
    hl2 = (df['High'] + df['Low']) / 2
    upper = hl2 + mult * atr_val
    lower = hl2 - mult * atr_val
    trend = pd.Series(0, index=df.index)
    st    = pd.Series(0.0, index=df.index)
    for i in range(1, len(df)):
        c = df['Close'].iloc[i]
        if c > upper.iloc[i-1]:
            trend.iloc[i] = 1; st.iloc[i] = lower.iloc[i]
        elif c < lower.iloc[i-1]:
            trend.iloc[i] = -1; st.iloc[i] = upper.iloc[i]
        else:
            trend.iloc[i] = trend.iloc[i-1]
            st.iloc[i] = (max(lower.iloc[i], st.iloc[i-1])
                          if trend.iloc[i] == 1
                          else min(upper.iloc[i], st.iloc[i-1]))
    return trend, st

def _stochastic(df: pd.DataFrame, k=14, d=3):
    lo = df['Low'].rolling(k).min()
    hi = df['High'].rolling(k).max()
    K  = 100 * (df['Close'] - lo) / (hi - lo).replace(0, np.nan)
    D  = K.rolling(d).mean()
    return K, D

def _obv(df: pd.DataFrame) -> pd.Series:
    direction = np.sign(df['Close'].diff())
    return (direction * df['Volume']).fillna(0).cumsum()

def _adx(df: pd.DataFrame, period=14):
    """Average Directional Index — measures TREND STRENGTH (not direction).
    >25 = trending, 20-25 = weak, <20 = choppy/no trend."""
    high, low, close = df['High'], df['Low'], df['Close']
    plus_dm  = high.diff()
    minus_dm = -low.diff()
    plus_dm[plus_dm < 0] = 0
    minus_dm[minus_dm < 0] = 0
    # Where +DM and -DM both move, keep the larger
    mask = plus_dm < minus_dm
    plus_dm[mask] = 0
    mask2 = minus_dm < plus_dm
    minus_dm[mask2] = 0

    tr1 = high - low
    tr2 = (high - close.shift()).abs()
    tr3 = (low - close.shift()).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    atr = tr.ewm(alpha=1/period, adjust=False).mean()
    plus_di  = 100 * (plus_dm.ewm(alpha=1/period, adjust=False).mean() / atr.replace(0, np.nan))
    minus_di = 100 * (minus_dm.ewm(alpha=1/period, adjust=False).mean() / atr.replace(0, np.nan))
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx = dx.ewm(alpha=1/period, adjust=False).mean()
    return adx

def _choppiness(df: pd.DataFrame, period=14):
    """Choppiness Index 0-100. >61.8 = choppy/sideways, <38.2 = trending."""
    high, low, close = df['High'], df['Low'], df['Close']
    tr1 = high - low
    tr2 = (high - close.shift()).abs()
    tr3 = (low - close.shift()).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr_sum = tr.rolling(period).sum()
    high_max = high.rolling(period).max()
    low_min  = low.rolling(period).min()
    rng = (high_max - low_min).replace(0, np.nan)
    chop = 100 * np.log10(atr_sum / rng) / np.log10(period)
    return chop

def compute_indicators(df: pd.DataFrame) -> IndicatorSet:
    if len(df) < 20:
        return IndicatorSet(price=float(df['Close'].iloc[-1]) if len(df) else 0)

    c = df['Close']
    ind = IndicatorSet()
    ind.price = float(c.iloc[-1])

    # EMAs
    ind.ema9   = float(_ema(c, 9).iloc[-1])
    ind.ema21  = float(_ema(c, 21).iloc[-1])
    ind.ema50  = float(_ema(c, 50).iloc[-1]) if len(df) >= 50 else float(_ema(c, len(df)).iloc[-1])
    ind.ema200 = float(_ema(c, 200).iloc[-1]) if len(df) >= 200 else float(_ema(c, min(len(df),50)).iloc[-1])

    # VWAP (intraday — resets each day)
    today = df.index[-1].date() if hasattr(df.index[-1], 'date') else None
    if today:
        today_df = df[df.index.date == today]
        if not today_df.empty:
            vw = _vwap(today_df)
            ind.vwap = float(vw.iloc[-1]) if not vw.empty else float(_vwap(df).iloc[-1])
        else:
            ind.vwap = float(_vwap(df).iloc[-1])
    else:
        ind.vwap = float(_vwap(df).iloc[-1])

    # RSI
    rsi_s = _rsi(c, 14)
    ind.rsi = float(rsi_s.iloc[-1]) if not np.isnan(rsi_s.iloc[-1]) else 50.0

    # MACD
    ml, ms, mh = _macd(c)
    ind.macd        = float(ml.iloc[-1]) if not np.isnan(ml.iloc[-1]) else 0.0
    ind.macd_signal = float(ms.iloc[-1]) if not np.isnan(ms.iloc[-1]) else 0.0
    ind.macd_hist   = float(mh.iloc[-1]) if not np.isnan(mh.iloc[-1]) else 0.0

    # Bollinger Bands
    bu, bm, bl = _bb(c, 20)
    ind.bb_upper = float(bu.iloc[-1]) if not np.isnan(bu.iloc[-1]) else ind.price * 1.02
    ind.bb_mid   = float(bm.iloc[-1]) if not np.isnan(bm.iloc[-1]) else ind.price
    ind.bb_lower = float(bl.iloc[-1]) if not np.isnan(bl.iloc[-1]) else ind.price * 0.98
    ind.bb_width = (ind.bb_upper - ind.bb_lower) / ind.bb_mid if ind.bb_mid else 0

    # Stochastic
    sk, sd = _stochastic(df)
    ind.stoch_k = float(sk.iloc[-1]) if not np.isnan(sk.iloc[-1]) else 50.0
    ind.stoch_d = float(sd.iloc[-1]) if not np.isnan(sd.iloc[-1]) else 50.0

    # ATR
    atr_s = _atr(df, 14)
    ind.atr = float(atr_s.iloc[-1]) if not np.isnan(atr_s.iloc[-1]) else ind.price * 0.005

    # Supertrend
    try:
        st_t, st_v = _supertrend(df, 10, 3)
        ind.st_trend = int(st_t.iloc[-1])
        ind.st_val   = float(st_v.iloc[-1])
    except:
        ind.st_trend = 0; ind.st_val = ind.price

    # Volume
    vol = df['Volume']
    ind.vol_avg10 = float(vol.rolling(10).mean().iloc[-1]) or 1.0
    ind.vol_ratio = float(vol.iloc[-1]) / ind.vol_avg10 if ind.vol_avg10 > 0 else 1.0

    # OBV slope
    obv_s = _obv(df)
    if len(obv_s) >= 6:
        ind.obv_slope = float((obv_s.iloc[-1] - obv_s.iloc[-6]) / (abs(obv_s.iloc[-6]) + 1))

    # PDH / PDL
    if today:
        yest = df[df.index.date < today]
        if len(yest) >= 5:
            ind.pdh = float(yest['High'].max())
            ind.pdl = float(yest['Low'].min())
        else:
            n = max(len(df)//4, 5)
            ind.pdh = float(df['High'].iloc[:n].max())
            ind.pdl = float(df['Low'].iloc[:n].min())

    # Momentum
    ind.momentum_5  = float((c.iloc[-1]-c.iloc[-6])/c.iloc[-6]*100) if len(df)>=6 else 0
    ind.momentum_10 = float((c.iloc[-1]-c.iloc[-11])/c.iloc[-11]*100) if len(df)>=11 else 0

    # ADX (trend strength) + Choppiness Index
    try:
        adx_s = _adx(df, 14)
        ind.adx = float(adx_s.iloc[-1]) if not np.isnan(adx_s.iloc[-1]) else 0
    except Exception:
        ind.adx = 0
    try:
        chop_s = _choppiness(df, 14)
        ind.chop = float(chop_s.iloc[-1]) if not np.isnan(chop_s.iloc[-1]) else 50
    except Exception:
        ind.chop = 50

    # Determine market condition from ADX + Choppiness + BB width
    # Trending: ADX>25 AND chop<45
    # Choppy:   ADX<20 OR chop>61
    if ind.adx >= 25 and ind.chop < 45:
        ind.market_condition = 'trending'
    elif ind.adx < 20 or ind.chop > 61:
        ind.market_condition = 'choppy'
    else:
        ind.market_condition = 'weak'

    return ind

def ind_to_dict(ind: IndicatorSet) -> dict:
    result = {}
    for k, v in ind.__dict__.items():
        if isinstance(v, (np.floating, float)):
            result[k] = round(float(v), 4) if not np.isnan(float(v)) else 0.0
        elif isinstance(v, (np.integer, int)):
            result[k] = int(v)
        elif isinstance(v, np.bool_):
            result[k] = bool(v)
        else:
            result[k] = v
    return result
