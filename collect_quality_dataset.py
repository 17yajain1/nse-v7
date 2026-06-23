"""
collect_quality_dataset.py — Backfill a feature-rich, outcome-labeled dataset
of Quality Trades across a date range, for win/loss analysis.

WHAT IT DOES
  For each trading day in the range, for each of the full Nifty-100 symbols, it
  replays the EXACT quality-trade logic (same as the live Quality tab + backtest),
  using the REAL point-in-time Nifty regime (no look-ahead), and records every
  trade that passed the 11-check quality filter — together with the FEATURES we
  want to analyze and the WIN/LOSS outcome.

  Output: quality_dataset.json  (one row per quality trade, with features + outcome)

HONEST CAVEATS (read these)
  • Backtest fills are optimistic (no slippage, clean T1/SL). Win RATE will be
    rosier than live. Use this to find WHAT SEPARATES winners from losers, not to
    predict real returns.
  • Older dates may fall back to Yahoo 5-min data, which is unreliable/sparse
    beyond ~30 days. The script logs the data SOURCE and row count per day so you
    can judge which days are trustworthy. Treat 'yahoo_fallback' days with caution.
  • Stability tier is approximated (30-min flip history can't be replayed).

USAGE (run from your NSE_v7 folder, with your Upstox token active):
    python collect_quality_dataset.py 2026-04-01 2026-05-22

  Optional 3rd arg = min confidence (default 70):
    python collect_quality_dataset.py 2026-04-01 2026-05-22 70
"""

import sys, json
from datetime import datetime, timedelta

import pandas as pd

# Import the project's own building blocks (run from the project folder)
from upstox_data import get_historical_candles, NIFTY100
from signal_engine import generate_signal, signal_to_dict
from signal_history import _quality_checks
from market_regime import _trend_from_emas, _adx_chop, apply_regime_filter

try:
    from levels import compute_levels
    HAVE_LEVELS = True
except Exception:
    HAVE_LEVELS = False


def time_bucket(mins):
    """Group entry time into intraday buckets for analysis."""
    if mins < 10 * 60 + 30:  return 'pre-10:30'
    if mins < 11 * 60 + 30:  return '10:30-11:30'
    if mins < 12 * 60 + 30:  return '11:30-12:30'
    if mins < 13 * 60 + 30:  return '12:30-13:30'
    if mins < 14 * 60 + 30:  return '13:30-14:30'
    return '14:30+'


def build_regime_fn(date_str):
    """Return a regime_as_of(ts) function for this day, mirroring the live backtest."""
    nifty_df = None
    try:
        target = datetime.strptime(date_str, '%Y-%m-%d')
        nstart = (target - timedelta(days=14)).strftime('%Y-%m-%d')
        for nsym in ('NIFTY', 'RELIANCE'):
            ndf, _src = get_historical_candles(nsym, '5m', from_date=nstart, to_date=date_str)
            if ndf is not None and len(ndf) >= 50:
                nifty_df = ndf
                break
    except Exception:
        nifty_df = None

    def regime_as_of(ts):
        if nifty_df is None:
            return {'available': True, 'trend': 'sideways', 'strength': 20,
                    'condition': 'weak', 'adx': 22, 'chop': 50}
        try:
            window = nifty_df[nifty_df.index <= ts]
            if len(window) < 50:
                return {'available': True, 'trend': 'sideways', 'strength': 20,
                        'condition': 'weak', 'adx': 22, 'chop': 50}
            r5 = _trend_from_emas(window)
            r15 = {'trend': 'unknown', 'strength': 0}
            try:
                w15 = window.resample('15min').agg({
                    'Open': 'first', 'High': 'max', 'Low': 'min',
                    'Close': 'last', 'Volume': 'sum'}).dropna()
                if len(w15) >= 20:
                    r15 = _trend_from_emas(w15)
            except Exception:
                pass
            trends = [r5['trend'], r15['trend']]
            if trends.count('up') >= 1 and 'down' not in trends:
                overall = 'up'
            elif trends.count('down') >= 1 and 'up' not in trends:
                overall = 'down'
            else:
                overall = 'sideways'
            avg_strength = (r5['strength'] + r15['strength']) / 2
            adx, chop = _adx_chop(window)
            if adx >= 25 and chop < 45:
                condition = 'trending'
            elif adx < 20 or chop > 61:
                condition = 'choppy'
            else:
                condition = 'weak'
            return {'available': True, 'trend': overall, 'strength': round(avg_strength),
                    'condition': condition, 'adx': round(adx, 1), 'chop': round(chop, 1)}
        except Exception:
            return {'available': True, 'trend': 'sideways', 'strength': 20,
                    'condition': 'weak', 'adx': 22, 'chop': 50}

    return regime_as_of, nifty_df


def backtest_symbol_day(sym, date_str, regime_as_of, min_conf=70):
    """Replay one symbol on one day; return list of feature-rich quality trades."""
    out = []
    try:
        target = datetime.strptime(date_str, '%Y-%m-%d')
        start  = (target - timedelta(days=14)).strftime('%Y-%m-%d')
        df_all, src = get_historical_candles(sym, '5m', from_date=start, to_date=date_str)
        if df_all is None or len(df_all) < 40:
            return out, src
        target_date = target.date()
        if hasattr(df_all.index[0], 'date'):
            df_day = df_all[df_all.index.date == target_date]
            df_pre = df_all[df_all.index.date < target_date]
        else:
            df_day = df_all.tail(78); df_pre = df_all.iloc[:-78]
        if len(df_day) < 15:
            return out, src

        in_trade = False
        feat = {}
        t_entry = t_sl = t_t1 = 0.0
        t_sig = t_time = ''

        for i, (ts, row) in enumerate(df_day.iterrows()):
            h = ts.hour if hasattr(ts, 'hour') else 11
            m = ts.minute if hasattr(ts, 'minute') else 0
            mins = h * 60 + m

            # Manage an open trade → record outcome
            if in_trade:
                hit = None
                if t_sig == 'BUY':
                    if row.Low <= t_sl: hit = ('LOSS', t_sl)
                    elif row.High >= t_t1: hit = ('WIN', t_t1)
                else:
                    if row.High >= t_sl: hit = ('LOSS', t_sl)
                    elif row.Low <= t_t1: hit = ('WIN', t_t1)
                if hit:
                    outcome, exitp = hit
                    pnl = ((exitp - t_entry)/t_entry*100) if t_sig=='BUY' else ((t_entry-exitp)/t_entry*100)
                    rec = dict(feat); rec.update({
                        'exit_time': str(ts)[:16], 'exit_price': round(exitp,2),
                        'outcome': outcome, 'won': outcome=='WIN', 'pnl_pct': round(pnl,2),
                        'eod_close': False})
                    out.append(rec); in_trade = False

            if i % 3 != 0: continue
            if not (10*60+30 <= mins < 15*60): continue
            slice_df = pd.concat([df_pre, df_day.iloc[:i+1]])
            if len(slice_df) < 30: continue

            try:
                result = generate_signal(slice_df, sym)
                if in_trade or result.signal == 'WAIT': continue
                if result.confidence < min_conf or result.rr < 1.5: continue
                d = signal_to_dict(result)
                regime = regime_as_of(ts)
                regime_check = apply_regime_filter(result.signal, result.confidence, regime)
                adj_conf = regime_check.get('adjusted_confidence', result.confidence)
                d['regime'] = regime; d['regime_check'] = regime_check
                if adj_conf < min_conf: continue
                vol_ratio = d.get('indicators', {}).get('vol_ratio', 1.0)
                has_tier1 = d.get('has_tier1_pattern', False)
                sim_tier = 'INSTANT' if (has_tier1 and adj_conf>=80 and vol_ratio>=1.5) else 'CONFIRMED'
                candle_dt = ts.to_pydatetime() if hasattr(ts,'to_pydatetime') else ts
                qc = _quality_checks(result.signal, adj_conf, result.rr, sim_tier,
                                     has_tier1, vol_ratio, d, candle_dt=candle_dt)
                if not qc['is_quality_trade']: continue

                ind = d.get('indicators', {})
                # Stock S/R distance (optional)
                stock_sup_dist = stock_res_dist = None
                if HAVE_LEVELS:
                    try:
                        lv = compute_levels(result.entry, intraday_df=slice_df)
                        if lv.get('nearest_support'):    stock_sup_dist = lv['nearest_support']['distance_pct']
                        if lv.get('nearest_resistance'): stock_res_dist = lv['nearest_resistance']['distance_pct']
                    except Exception: pass

                # All detected patterns (names + count + tiers), not just primary
                pats = d.get('patterns', []) or []
                pat_names = [p.get('name','') for p in pats]
                tier1_count = sum(1 for p in pats if p.get('tier') == 1)
                bull_pat = sum(1 for p in pats if p.get('type') == 'bull')
                bear_pat = sum(1 for p in pats if p.get('type') == 'bear')

                bull_score = d.get('bull_score', 0)
                bear_score = d.get('bear_score', 0)
                score_gap  = abs(bull_score - bear_score)

                # ── The FEATURE SET we will analyze ──
                feat = {
                    'date': date_str, 'symbol': sym, 'signal': result.signal,
                    'entry_time': str(ts)[:16], 'entry': round(result.entry,2),
                    'sl': round(result.sl,2), 't1': round(result.t1,2),
                    'confidence': adj_conf, 'rr': round(result.rr,2),
                    'quality_score': qc['quality_score'],
                    'tier': sim_tier,
                    'time_bucket': time_bucket(mins),
                    # Nifty regime at entry
                    'nifty_trend': regime.get('trend'),
                    'nifty_condition': regime.get('condition'),
                    'nifty_adx': regime.get('adx'),
                    'nifty_chop': regime.get('chop'),
                    'nifty_strength': regime.get('strength'),
                    'aligned': regime_check.get('aligned'),
                    # Stock regime/volume
                    'vol_ratio': round(vol_ratio,2),
                    'stock_adx': round(ind.get('adx',0),1),
                    'stock_chop': round(ind.get('chop',0),1),
                    'has_tier1': has_tier1,
                    # Pattern detail (ALL patterns, not just primary)
                    'primary_pattern': (d.get('primary_reason','')[:40]),
                    'pattern_names': '; '.join(pat_names)[:120],
                    'pattern_count': len(pats),
                    'tier1_count': tier1_count,
                    'bull_pattern_count': bull_pat,
                    'bear_pattern_count': bear_pat,
                    # Bull/bear conviction (how lopsided the signal was)
                    'bull_score': round(bull_score,1),
                    'bear_score': round(bear_score,1),
                    'score_gap': round(score_gap,1),
                    # Key indicator values at entry
                    'rsi': round(ind.get('rsi',50),1),
                    'macd': round(ind.get('macd',0),3),
                    'macd_hist': round(ind.get('macd_hist',0),3),
                    'stoch_k': round(ind.get('stoch_k',50),1),
                    'stoch_d': round(ind.get('stoch_d',50),1),
                    'obv_slope': round(ind.get('obv_slope',0),3),
                    'supertrend': ind.get('st_trend'),
                    'price_vs_vwap': round((result.entry - ind.get('vwap', result.entry)), 2),
                    # S/R distances
                    'stock_sup_dist': stock_sup_dist,
                    'stock_res_dist': stock_res_dist,
                }
                in_trade = True
                t_entry, t_sl, t_t1, t_sig, t_time = result.entry, result.sl, result.t1, result.signal, str(ts)[:16]
            except Exception:
                pass

        # Force-close at EOD
        if in_trade and len(df_day):
            ep = float(df_day.iloc[-1].Close)
            pnl = (ep - t_entry)/t_entry*100 if t_sig=='BUY' else (t_entry-ep)/t_entry*100
            outcome = 'WIN' if pnl > 0 else 'LOSS'
            rec = dict(feat); rec.update({
                'exit_time': str(df_day.index[-1])[:16], 'exit_price': round(ep,2),
                'outcome': outcome, 'won': pnl>0, 'pnl_pct': round(pnl,2),
                'eod_close': True})
            out.append(rec)
        return out, src
    except Exception as e:
        return out, f'error:{e}'


def daterange(start, end):
    d = start
    while d <= end:
        if d.weekday() < 5:  # Mon-Fri
            yield d
        d += timedelta(days=1)


def main():
    if len(sys.argv) < 3:
        print("Usage: python collect_quality_dataset.py START END [min_conf]")
        print("  e.g. python collect_quality_dataset.py 2026-04-01 2026-05-22 70")
        return
    start = datetime.strptime(sys.argv[1], '%Y-%m-%d')
    end   = datetime.strptime(sys.argv[2], '%Y-%m-%d')
    min_conf = int(sys.argv[3]) if len(sys.argv) > 3 else 70

    all_rows = []
    day_log = []
    symbols = NIFTY100  # FULL Nifty 100, not top 30

    for d in daterange(start, end):
        ds = d.strftime('%Y-%m-%d')
        regime_as_of, nifty_df = build_regime_fn(ds)
        nifty_ok = nifty_df is not None and len(nifty_df) >= 50
        day_rows = []
        sources = {}
        for sym in symbols:
            rows, src = backtest_symbol_day(sym, ds, regime_as_of, min_conf)
            day_rows.extend(rows)
            sources[src] = sources.get(src, 0) + 1
        all_rows.extend(day_rows)
        # Data-quality log for this day
        main_src = max(sources, key=sources.get) if sources else 'none'
        wins = sum(1 for r in day_rows if r['won'])
        day_log.append({'date': ds, 'trades': len(day_rows), 'wins': wins,
                        'nifty_regime_ok': nifty_ok, 'main_source': main_src})
        print(f"{ds}: {len(day_rows):3d} trades, {wins:3d} wins | "
              f"nifty_regime={'OK' if nifty_ok else 'MISSING'} | data={main_src}")

    out = {'generated': datetime.now().isoformat(),
           'range': [sys.argv[1], sys.argv[2]], 'min_conf': min_conf,
           'total_trades': len(all_rows),
           'day_log': day_log, 'trades': all_rows}
    with open('quality_dataset.json', 'w') as f:
        json.dump(out, f, indent=2, default=str)

    wins = sum(1 for r in all_rows if r['won'])
    n = len(all_rows)
    print("\n" + "="*50)
    print(f"DONE. {n} quality trades collected → quality_dataset.json")
    if n:
        print(f"Overall: {wins} wins ({wins/n*100:.1f}%)  "
              f"avg PnL {sum(r['pnl_pct'] for r in all_rows)/n:+.3f}%")
    yahoo_days = sum(1 for d in day_log if 'yahoo' in str(d['main_source']))
    if yahoo_days:
        print(f"⚠️ {yahoo_days} day(s) used Yahoo fallback data — treat those as low-confidence.")
    print("Next: run  python analyze_quality_dataset.py")


if __name__ == '__main__':
    main()
