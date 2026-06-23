"""
eod_analysis.py — End of Day Star Trades Analyzer

Takes all Star Trades from today and checks actual price action:
  - Did T1 hit before SL? → WIN ✅
  - Did SL hit before T1? → LOSS ❌
  - Neither hit by 3:30 PM? → TIMEOUT ⏱

Segments analysis by:
  - Tier (INSTANT vs CONFIRMED vs STABLE)
  - Signal type (BUY vs SHORT)
  - Confidence band (70-80, 80-90, 90+)
  - Time of day (10:30-12 vs 12-14 vs 14-15:30)
  - R:R ratio
  - Pattern type

This is the truth-teller. Strategy edge = winrate × avg_RR > 1.0
"""

import os, json
from datetime import datetime, timedelta
from typing import Dict, List, Optional


def analyze_star_trades(star_trades: list, get_candles_fn) -> dict:
    """
    For each star trade, fetch today's 5m candles after the signal time,
    check if T1 or SL was hit first.
    
    star_trades: list of star trade dicts from signal_history
    get_candles_fn: function(symbol, interval, from_date, to_date) -> (df, source)
    
    Returns full analysis with segments.
    """
    if not star_trades:
        return _empty_result()
    
    results = []
    today = datetime.now().date()
    today_str = today.strftime('%Y-%m-%d')
    
    for trade in star_trades:
        try:
            outcome = _check_outcome(trade, get_candles_fn, today_str)
            if outcome:
                results.append({**trade, **outcome})
        except Exception as e:
            print(f"[EOD] {trade.get('symbol')}: {e}")
            results.append({**trade, 'outcome': 'ERROR', 'pnl_pct': 0, 'exit_price': trade.get('entry',0), 'exit_time':'', 'reason':str(e)[:50]})
    
    return _segment_results(results)


def _check_outcome(trade: dict, get_candles_fn, today_str: str) -> dict:
    """Fetch candles after signal time, determine outcome."""
    symbol = trade['symbol']
    signal = trade['signal']
    entry  = float(trade['entry'])
    sl     = float(trade['sl'])
    t1     = float(trade['t1'])
    t2     = float(trade.get('t2', 0))
    sig_time = datetime.fromisoformat(trade['time'])

    # Fetch today's 5m candles
    df, source = get_candles_fn(symbol, '5m',
        from_date=sig_time.strftime('%Y-%m-%d'),
        to_date=today_str)
    
    if df is None or df.empty:
        return {'outcome': 'NO_DATA', 'pnl_pct': 0, 'exit_price': entry, 'exit_time':'', 'reason':'No candles available'}

    # Filter candles AFTER signal time
    if hasattr(df.index[0], 'tz_localize'):
        df.index = df.index.tz_localize(None) if df.index.tz else df.index
    
    after_signal = df[df.index > sig_time]
    if after_signal.empty:
        return {'outcome': 'PENDING', 'pnl_pct': 0, 'exit_price': entry, 'exit_time':'', 
                'reason':'Market still open or signal too recent'}
    
    # Walk forward through candles
    for ts, row in after_signal.iterrows():
        high = float(row.High)
        low  = float(row.Low)
        
        if signal == 'BUY':
            # SL hit first if low <= SL
            if low <= sl:
                # Both hit in same candle? Assume SL hit first (conservative)
                if high >= t1:
                    # Worst case
                    return {'outcome': 'LOSS', 'pnl_pct': round((sl-entry)/entry*100, 2), 
                            'exit_price': sl, 'exit_time': str(ts)[:16], 'reason':'SL hit'}
                return {'outcome': 'LOSS', 'pnl_pct': round((sl-entry)/entry*100, 2),
                        'exit_price': sl, 'exit_time': str(ts)[:16], 'reason':'SL hit'}
            if high >= t1:
                # Check if T2 also hit
                if t2 > 0 and high >= t2:
                    return {'outcome': 'WIN_T2', 'pnl_pct': round((t2-entry)/entry*100, 2),
                            'exit_price': t2, 'exit_time': str(ts)[:16], 'reason':'T2 hit'}
                return {'outcome': 'WIN', 'pnl_pct': round((t1-entry)/entry*100, 2),
                        'exit_price': t1, 'exit_time': str(ts)[:16], 'reason':'T1 hit'}
        else:  # SHORT
            if high >= sl:
                return {'outcome': 'LOSS', 'pnl_pct': round((entry-sl)/entry*100, 2),
                        'exit_price': sl, 'exit_time': str(ts)[:16], 'reason':'SL hit'}
            if low <= t1:
                if t2 > 0 and low <= t2:
                    return {'outcome': 'WIN_T2', 'pnl_pct': round((entry-t2)/entry*100, 2),
                            'exit_price': t2, 'exit_time': str(ts)[:16], 'reason':'T2 hit'}
                return {'outcome': 'WIN', 'pnl_pct': round((entry-t1)/entry*100, 2),
                        'exit_price': t1, 'exit_time': str(ts)[:16], 'reason':'T1 hit'}
    
    # Neither hit — close at last available price
    last = float(after_signal.iloc[-1].Close)
    pnl = (last-entry)/entry*100 if signal=='BUY' else (entry-last)/entry*100
    return {'outcome': 'TIMEOUT', 'pnl_pct': round(pnl, 2), 
            'exit_price': last, 'exit_time': str(after_signal.index[-1])[:16],
            'reason': f'Neither T1 nor SL hit. Closed at ₹{last:.2f}'}


def _segment_results(results: list) -> dict:
    """Slice the results into useful segments."""
    if not results:
        return _empty_result()

    wins  = [r for r in results if r['outcome'] in ('WIN', 'WIN_T2')]
    win_t2 = [r for r in results if r['outcome'] == 'WIN_T2']
    losses = [r for r in results if r['outcome'] == 'LOSS']
    timeouts = [r for r in results if r['outcome'] == 'TIMEOUT']
    pending = [r for r in results if r['outcome'] in ('PENDING','NO_DATA','ERROR')]
    
    closed = [r for r in results if r['outcome'] in ('WIN','WIN_T2','LOSS','TIMEOUT')]
    total = len(closed)
    
    win_rate = round(len(wins)/total*100, 1) if total else 0
    avg_pnl  = round(sum(r['pnl_pct'] for r in closed)/total, 2) if total else 0
    total_pnl = round(sum(r['pnl_pct'] for r in closed), 2)
    
    # Expectancy in R units
    avg_win = sum(r['pnl_pct'] for r in wins)/len(wins) if wins else 0
    avg_loss = abs(sum(r['pnl_pct'] for r in losses)/len(losses)) if losses else 1
    expectancy = round((len(wins)/total*avg_win - len(losses)/total*avg_loss), 2) if total else 0

    return {
        'overall': {
            'total_trades': len(results),
            'closed': total,
            'wins': len(wins),
            'win_t2': len(win_t2),
            'losses': len(losses),
            'timeouts': len(timeouts),
            'pending': len(pending),
            'win_rate': win_rate,
            'avg_pnl_pct': avg_pnl,
            'total_pnl_pct': total_pnl,
            'expectancy_pct': expectancy,
            'verdict': _verdict(win_rate, expectancy, total),
        },
        'by_tier': _segment_by(results, 'tier'),
        'by_signal': _segment_by(results, 'signal'),
        'by_confidence': _segment_by_confidence(results),
        'by_rr': _segment_by_rr(results),
        'by_hour': _segment_by_hour(results),
        'trades': results,  # all trades for detail view
    }


def _segment_by(results: list, key: str) -> dict:
    """Generic segmentation by a single key."""
    groups = {}
    for r in results:
        val = r.get(key, 'unknown')
        groups.setdefault(val, []).append(r)
    return {k: _calc_segment(v) for k, v in groups.items()}


def _segment_by_confidence(results: list) -> dict:
    """Bucket by confidence band."""
    buckets = {'70-80': [], '80-90': [], '90-100': []}
    for r in results:
        c = r.get('confidence', 0)
        if c < 80: buckets['70-80'].append(r)
        elif c < 90: buckets['80-90'].append(r)
        else: buckets['90-100'].append(r)
    return {k: _calc_segment(v) for k, v in buckets.items() if v}


def _segment_by_rr(results: list) -> dict:
    """Bucket by R:R."""
    buckets = {'1.5-1.7': [], '1.7-2.0': [], '2.0+': []}
    for r in results:
        rr = r.get('rr', 1.5)
        if rr < 1.7: buckets['1.5-1.7'].append(r)
        elif rr < 2.0: buckets['1.7-2.0'].append(r)
        else: buckets['2.0+'].append(r)
    return {k: _calc_segment(v) for k, v in buckets.items() if v}


def _segment_by_hour(results: list) -> dict:
    """Bucket by time of day."""
    buckets = {'09:15-10:30': [], '10:30-12:30': [], '12:30-14:00': [], '14:00-15:30': []}
    for r in results:
        try:
            h = datetime.fromisoformat(r['time']).hour
            m = datetime.fromisoformat(r['time']).minute
            mins = h*60 + m
            if mins < 10*60+30: buckets['09:15-10:30'].append(r)
            elif mins < 12*60+30: buckets['10:30-12:30'].append(r)
            elif mins < 14*60: buckets['12:30-14:00'].append(r)
            else: buckets['14:00-15:30'].append(r)
        except: pass
    return {k: _calc_segment(v) for k, v in buckets.items() if v}


def _calc_segment(trades: list) -> dict:
    """Calculate win rate + avg P&L for a group."""
    if not trades:
        return {'count':0, 'wins':0, 'losses':0, 'timeouts':0, 'win_rate':0, 'avg_pnl':0, 'total_pnl':0}
    closed = [t for t in trades if t['outcome'] in ('WIN','WIN_T2','LOSS','TIMEOUT')]
    wins = [t for t in trades if t['outcome'] in ('WIN','WIN_T2')]
    losses = [t for t in trades if t['outcome'] == 'LOSS']
    timeouts = [t for t in trades if t['outcome'] == 'TIMEOUT']
    return {
        'count': len(trades),
        'closed': len(closed),
        'wins': len(wins),
        'losses': len(losses),
        'timeouts': len(timeouts),
        'win_rate': round(len(wins)/len(closed)*100, 1) if closed else 0,
        'avg_pnl': round(sum(t['pnl_pct'] for t in closed)/len(closed), 2) if closed else 0,
        'total_pnl': round(sum(t['pnl_pct'] for t in closed), 2),
    }


def _verdict(win_rate: float, expectancy: float, n: int) -> str:
    """Plain-English verdict."""
    if n < 3:
        return '⚠️ Too few trades for reliable conclusion. Need 10+ trades.'
    if expectancy > 0.5 and win_rate >= 55:
        return '✅ STRATEGY HAS EDGE — winrate above 55% with positive expectancy. Trade with confidence.'
    elif expectancy > 0 and win_rate >= 50:
        return '⚡ MARGINAL EDGE — barely profitable. Be selective, focus on highest tier signals only.'
    elif expectancy <= 0:
        return '❌ NO EDGE — losing money on average. Strategy not working today, paper trade until edge returns.'
    else:
        return '⚠️ MIXED — winrate low but R:R compensates. Watch for more data.'


def _empty_result():
    return {
        'overall': {'total_trades':0,'closed':0,'wins':0,'win_t2':0,'losses':0,
                    'timeouts':0,'pending':0,'win_rate':0,'avg_pnl_pct':0,
                    'total_pnl_pct':0,'expectancy_pct':0,
                    'verdict':'No star trades yet today'},
        'by_tier': {}, 'by_signal': {}, 'by_confidence': {}, 'by_rr': {}, 'by_hour': {},
        'trades': []
    }
