"""
NSE Intraday Signal Engine — Flask App
Run: python app.py
"""
import os, json, traceback, warnings
warnings.filterwarnings('ignore')

from levels import compute_levels, proximity_alert
from flask import Flask, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider

class NumpyJSONProvider(DefaultJSONProvider):
    """Flask JSON provider — handles all numpy types safely."""
    def default(self, obj):
        if isinstance(obj, np.integer):   return int(obj)
        if isinstance(obj, np.floating):  return None if np.isnan(obj) else float(obj)
        if isinstance(obj, np.bool_):     return bool(obj)
        if isinstance(obj, np.ndarray):   return obj.tolist()
        return super().default(obj)

    def dumps(self, obj, **kwargs):
        return super().dumps(self._sanitize(obj), **kwargs)

    def _sanitize(self, obj):
        """Recursively convert numpy types to Python natives."""
        if isinstance(obj, dict):
            return {k: self._sanitize(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [self._sanitize(i) for i in obj]
        if isinstance(obj, np.integer):   return int(obj)
        if isinstance(obj, np.floating):  return None if np.isnan(obj) else float(obj)
        if isinstance(obj, np.bool_):     return bool(obj)
        if isinstance(obj, np.ndarray):   return obj.tolist()
        if isinstance(obj, float) and (obj != obj): return None  # NaN check
        return obj
from datetime import datetime, timedelta
import pandas as pd
import numpy as np
import concurrent.futures

from upstox_data import (get_historical_candles, get_live_quote,
                          get_batch_quotes, check_token, NIFTY50,
                          _yahoo_fallback, _make_demo,
                          set_memory_token, get_token_info, exchange_code_for_token)
from signal_engine import generate_signal, signal_to_dict
from indicators import compute_indicators
from signal_history import (record_check, get_history, get_star_trades,
                              get_quality_trades, mark_quality_trade,
                              clear_history, get_stats)
from upstox_data import NIFTY100, NIFTY100_KEYS
from eod_analysis import analyze_star_trades
from track_record import record_eod, get_calibration, get_trusted_bands, reset_track_record
from market_regime import get_market_regime, apply_regime_filter

app = Flask(__name__, static_folder='static')
app.json_provider_class = NumpyJSONProvider
app.json = NumpyJSONProvider(app)

NIFTY50_LIST = NIFTY50[:30]  # top 30 for scanner speed

# ─────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

# ── Token status ──
@app.route('/api/token_status')
def token_status():
    info = get_token_info()
    # Also do a live API test if token present
    if info['has_token']:
        result = check_token()
        info['api_status']  = result.get('status','')
        info['active_broker'] = result.get('active_broker','none')
    else:
        info['api_status']   = 'No token — using Yahoo Finance fallback'
        info['active_broker'] = 'yahoo'
    return jsonify(info)

# ── Set token from UI ──
@app.route('/api/set_token', methods=['POST'])
def api_set_token():
    """Accept access token pasted directly in browser UI."""
    data  = request.get_json(force=True)
    token = data.get('token','').strip()
    if not token or len(token) < 20:
        return jsonify({'ok': False, 'error': 'Token too short — paste the full token'}), 400
    ok = set_memory_token(token)
    if ok:
        # Quick test
        result = check_token()
        return jsonify({'ok': True, 'status': result.get('status','Token saved'), 
                        'preview': token[:20]+'...'})
    return jsonify({'ok': False, 'error': 'Failed to save token'}), 500

# ── OAuth exchange: API Key + Secret + auth_code → access_token ──
@app.route('/api/exchange_token', methods=['POST'])
def api_exchange_token():
    """Exchange Upstox auth_code for access_token using API Key + Secret."""
    data       = request.get_json(force=True)
    api_key    = data.get('api_key','').strip()
    api_secret = data.get('api_secret','').strip()
    auth_code  = data.get('auth_code','').strip()

    if not all([api_key, api_secret, auth_code]):
        return jsonify({'ok': False, 'error': 'api_key, api_secret and auth_code are all required'}), 400
    try:
        result = exchange_code_for_token(api_key, api_secret, auth_code)
        token  = result.get('access_token','')
        if token:
            set_memory_token(token)
            return jsonify({'ok': True, 'token_preview': token[:20]+'...', 
                            'message': '✅ Token obtained and saved! Live data ready.'})
        return jsonify({'ok': False, 'error': f'No token in response: {result}'}), 400
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

# ── Get Upstox auth URL (for OAuth flow) ──
@app.route('/api/auth_url')
def api_auth_url():
    api_key = request.args.get('api_key','')
    redirect = os.environ.get('UPSTOX_REDIRECT_URI', 'http://127.0.0.1:3000/')
    url = (f'https://api.upstox.com/v2/login/authorization/dialog'
           f'?client_id={api_key}&redirect_uri={redirect}&response_type=code')
    return jsonify({'url': url, 'redirect_uri': redirect})

# ── Single stock signal ──
@app.route('/api/signal')
def api_signal():
    sym      = request.args.get('symbol','RELIANCE').upper().replace('.NS','')
    interval = request.args.get('interval','5m')
    try:
        df, source = get_historical_candles(sym, interval)
        if df is None or df.empty:
            return jsonify({'error': f'No data for {sym}. Check symbol.'}), 404
        result = generate_signal(df, sym, source)
        result.is_demo = (source in ('yahoo_fallback','demo'))
        d = signal_to_dict(result)
        d['source'] = source
        # ── Market Regime Filter ──
        regime = get_market_regime(get_historical_candles)
        regime_check = apply_regime_filter(d['signal'], d['confidence'], regime)
        d['regime'] = regime
        d['regime_check'] = regime_check
        # Apply regime-adjusted confidence
        if regime_check.get('adjusted_confidence') is not None:
            d['original_confidence'] = d['confidence']
            d['confidence'] = regime_check['adjusted_confidence']
        # Record check + enrich with stability info
        stability = record_check(sym, d)
        d.update(stability)
        d['signal_history'] = get_history(sym, minutes=30)
        return jsonify(d)
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

# ── Star Trades ──
@app.route('/api/star_trades')
def api_star_trades():
    return jsonify({
        'trades': get_star_trades(limit=100),
        'stats': get_stats(),
        'timestamp': datetime.now().isoformat(),
    })

@app.route('/api/star_trades/scan', methods=['POST'])
def api_star_scan():
    """Scan all Nifty 100 stocks and update star trades log."""
    interval = request.args.get('interval','5m')
    scanned = 0
    new_stars = 0

    # Get market regime ONCE for the whole scan (cached)
    regime = get_market_regime(get_historical_candles)

    def scan_one(sym):
        nonlocal scanned, new_stars
        try:
            df, source = get_historical_candles(sym, interval)
            if df is None or len(df) < 20:
                return
            r = generate_signal(df, sym, source)
            d = signal_to_dict(r)
            # Apply regime filter — penalize tide-fighting signals
            regime_check = apply_regime_filter(d['signal'], d['confidence'], regime)
            d['regime_check'] = regime_check
            if regime_check.get('adjusted_confidence') is not None:
                d['confidence'] = regime_check['adjusted_confidence']
            d['regime_aligned'] = regime_check.get('aligned')
            stability = record_check(sym, d)
            scanned += 1
            if stability['is_star_trade']:
                new_stars += 1
        except Exception as e:
            print(f"[StarScan] {sym}: {e}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        list(ex.map(scan_one, NIFTY100))

    return jsonify({
        'scanned': scanned,
        'new_stars': new_stars,
        'total_stars': get_stats()['total_star_trades'],
        'trades': get_star_trades(limit=50),
    })

@app.route('/api/eod_analysis')
def api_eod_analysis():
    """End-of-day analysis of all star trades — wins, losses, segments."""
    save = request.args.get('save', 'false') == 'true'
    trades = get_star_trades(limit=200)
    if not trades:
        result = analyze_star_trades([], get_historical_candles)
        result['calibration'] = get_calibration()
        return jsonify(result)
    result = analyze_star_trades(trades, get_historical_candles)
    result['timestamp'] = datetime.now().isoformat()
    # Save into permanent track record (only if user clicks "Save to Track Record")
    if save:
        record_eod(result)
        result['saved'] = True
    result['calibration'] = get_calibration()
    return jsonify(result)

# ── Quality Trades (v2.4) ──

@app.route('/api/quality_trades')
def api_quality_trades():
    """Return today's quality trade log, RE-VALIDATED against the current
    Nifty regime so stale trades (logged when Nifty wasn't choppy but now is,
    or when the tide has flipped) are flagged as no longer valid."""
    trades = get_quality_trades(limit=200)

    # Fetch the CURRENT Nifty regime once (force fresh — don't trust 2-min cache here)
    try:
        regime_now = get_market_regime(get_historical_candles, force=True)
    except Exception:
        regime_now = {'condition': 'unknown', 'trend': 'unknown', 'available': False}

    nifty_choppy_now = (regime_now.get('condition') == 'choppy')
    nifty_trend_now  = regime_now.get('trend', 'unknown')  # up/down/sideways

    for t in trades:
        reasons = []
        # 1. Is Nifty choppy RIGHT NOW?
        if nifty_choppy_now:
            reasons.append('Nifty now CHOPPY')
        # 2. Does the trade still align with the current tide?
        sig = t.get('signal')
        if nifty_trend_now == 'sideways':
            reasons.append('Nifty now SIDEWAYS (no tide)')
        elif sig == 'BUY' and nifty_trend_now == 'down':
            reasons.append('Tide flipped DOWN — BUY now fights tide')
        elif sig == 'SHORT' and nifty_trend_now == 'up':
            reasons.append('Tide flipped UP — SHORT now fights tide')
        # 3. Is it past 3 PM now (signal too old to act on)?
        from datetime import datetime as _dt
        if _dt.now().hour * 60 + _dt.now().minute >= 15 * 60:
            reasons.append('After 3:00 PM')

        t['still_valid'] = (len(reasons) == 0)
        t['stale_reasons'] = reasons

    valid_count = sum(1 for t in trades if t.get('still_valid'))

    return jsonify({
        'trades': trades,
        'stats':  get_stats(),
        'regime_now': {
            'condition': regime_now.get('condition'),
            'trend': nifty_trend_now,
            'adx': regime_now.get('adx'),
            'chop': regime_now.get('chop'),
        },
        'valid_now': valid_count,
        'timestamp': datetime.now().isoformat(),
    })


@app.route('/api/quality_trades/scan', methods=['POST'])
def api_quality_scan():
    """Scan Nifty 100 and collect quality trades (same scan as star, quality filter is in record_check)."""
    interval = request.args.get('interval', '5m')
    scanned  = 0
    new_qual = 0

    regime = get_market_regime(get_historical_candles)

    def scan_one(sym):
        nonlocal scanned, new_qual
        try:
            df, source = get_historical_candles(sym, interval)
            if df is None or len(df) < 20:
                return
            r  = generate_signal(df, sym, source)
            d  = signal_to_dict(r)
            regime_check = apply_regime_filter(d['signal'], d['confidence'], regime)
            d['regime_check'] = regime_check
            d['regime']       = regime
            if regime_check.get('adjusted_confidence') is not None:
                d['confidence'] = regime_check['adjusted_confidence']
            d['regime_aligned'] = regime_check.get('aligned')
            stability = record_check(sym, d)
            scanned += 1
            if stability['is_quality_trade']:
                new_qual += 1
        except Exception as e:
            print(f"[QualScan] {sym}: {e}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        list(ex.map(scan_one, NIFTY100))

    return jsonify({
        'scanned':    scanned,
        'new_quality': new_qual,
        'total_quality': get_stats()['total_quality_trades'],
        'trades':     get_quality_trades(limit=100),
    })


@app.route('/api/quality_trades/mark', methods=['POST'])
def api_mark_quality_trade():
    """Mark a quality trade as traded, and optionally record WIN/LOSS/SKIP."""
    data    = request.get_json(force=True)
    symbol  = data.get('symbol', '').upper()
    sig_time = data.get('time', '')
    traded  = bool(data.get('traded', True))
    outcome = data.get('outcome')   # 'WIN' | 'LOSS' | 'SKIP' | None
    note    = data.get('note', '')

    if not symbol or not sig_time:
        return jsonify({'ok': False, 'error': 'symbol and time required'}), 400

    ok = mark_quality_trade(symbol, sig_time, traded, outcome, note)
    return jsonify({'ok': ok, 'message': f"{'Marked' if ok else 'Not found'}: {symbol}"})


@app.route('/api/quality_eod')
def api_quality_eod():
    """EOD analysis restricted to quality trades only."""
    save   = request.args.get('save', 'false') == 'true'
    trades = get_quality_trades(limit=200)
    if not trades:
        from eod_analysis import _empty_result
        result = _empty_result()
        result['quality_summary'] = {'total_quality': 0, 'traded': 0, 'wins': 0, 'losses': 0, 'win_rate': 0}
        return jsonify(result)

    result = analyze_star_trades(trades, get_historical_candles)
    result['timestamp'] = datetime.now().isoformat()

    # Add quality-specific summary (only trades the user marked as done)
    marked = [t for t in trades if t.get('traded')]
    wins   = [t for t in marked if t.get('trade_outcome') == 'WIN']
    losses = [t for t in marked if t.get('trade_outcome') == 'LOSS']
    result['quality_summary'] = {
        'total_quality': len(trades),
        'traded':  len(marked),
        'wins':    len(wins),
        'losses':  len(losses),
        'win_rate': round(len(wins) / len(marked) * 100, 1) if marked else 0,
    }

    if save:
        record_eod(result)
        result['saved'] = True
    result['calibration'] = get_calibration()
    return jsonify(result)


@app.route('/api/quality_backtest')
def api_quality_backtest():
    """
    Backtest with the FULL quality filter applied — the same 11 checks used
    in the live Quality Trade tab.  Returns only trades that would have passed
    the quality filter on the chosen date, with outcomes.
    """
    date_str = request.args.get('date', '')
    syms_raw = request.args.get('symbols', '')
    min_conf = int(request.args.get('min_conf', 70))
    syms     = ([s.strip().upper() for s in syms_raw.split(',') if s.strip()]
                if syms_raw else NIFTY100[:30])

    if not date_str:
        date_str = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

    try:
        target_dt = datetime.strptime(date_str, '%Y-%m-%d')
        days_ago  = (datetime.now() - target_dt).days
        if days_ago > 58:
            cutoff = (datetime.now() - timedelta(days=55)).strftime('%Y-%m-%d')
            return jsonify({
                'error': f'Date too old ({days_ago}d). Use after {cutoff}.',
                'trades': [], 'summary': {}, 'quality_buckets': {}
            })
    except ValueError:
        return jsonify({'error': f'Invalid date: {date_str}'}), 400

    all_trades = []

    # ── Replay the REAL Nifty regime for this day (no more faking) ──
    # Fetch Nifty 50 index 5-min candles once; build a function that returns the
    # regime "as of" any timestamp using only candles up to that point (no look-ahead).
    from market_regime import _trend_from_emas, _adx_chop, apply_regime_filter
    nifty_df = None
    try:
        target = datetime.strptime(date_str, '%Y-%m-%d')
        nstart = (target - timedelta(days=14)).strftime('%Y-%m-%d')
        # Try the index first, then RELIANCE as proxy (same fallback as live regime)
        for nsym in ('NIFTY', 'RELIANCE'):
            ndf, _ = get_historical_candles(nsym, '5m', from_date=nstart, to_date=date_str)
            if ndf is not None and len(ndf) >= 50:
                nifty_df = ndf
                break
    except Exception as e:
        print(f"[QBT] Nifty regime fetch failed: {e}")
        nifty_df = None

    def regime_as_of(ts):
        """Compute the Nifty regime using only index candles up to timestamp ts.
        Mirrors get_market_regime() but point-in-time for backtesting."""
        if nifty_df is None:
            # No index data — fall back to neutral (sideways) so signals aren't
            # blocked, but they also get NO free 'aligned' pass.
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

    def bt_one(sym):
        try:
            target = datetime.strptime(date_str, '%Y-%m-%d')
            start  = (target - timedelta(days=14)).strftime('%Y-%m-%d')

            df_all, _ = get_historical_candles(sym, '5m', from_date=start, to_date=date_str)
            if df_all is None or len(df_all) < 40:
                return []

            target_date = target.date()
            if hasattr(df_all.index[0], 'date'):
                df_day = df_all[df_all.index.date == target_date]
                df_pre = df_all[df_all.index.date < target_date]
            else:
                df_day = df_all.tail(78)
                df_pre = df_all.iloc[:-78]

            if len(df_day) < 15:
                return []

            trades   = []
            in_trade = False
            t_entry = t_sl = t_t1 = t_t2 = 0.0
            t_sig = t_time = ''
            t_conf = t_rr = 0
            t_qscore = 0
            t_hard = []
            t_qual = []

            for i, (ts, row) in enumerate(df_day.iterrows()):
                h    = ts.hour   if hasattr(ts, 'hour')   else 11
                m    = ts.minute if hasattr(ts, 'minute') else 0
                mins = h * 60 + m

                # Check open trade
                if in_trade:
                    if t_sig == 'BUY':
                        if row.Low <= t_sl:
                            trades.append(_mk_qt(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_sl, t_conf, t_rr, 'LOSS', t_qscore, t_hard, t_qual))
                            in_trade = False
                        elif row.High >= t_t1:
                            trades.append(_mk_qt(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_t1, t_conf, t_rr, 'WIN', t_qscore, t_hard, t_qual))
                            in_trade = False
                    else:
                        if row.High >= t_sl:
                            trades.append(_mk_qt(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_sl, t_conf, t_rr, 'LOSS', t_qscore, t_hard, t_qual))
                            in_trade = False
                        elif row.Low <= t_t1:
                            trades.append(_mk_qt(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_t1, t_conf, t_rr, 'WIN', t_qscore, t_hard, t_qual))
                            in_trade = False

                # Quality filter: only 10:30–14:00, every 3rd candle
                if i % 3 != 0:
                    continue
                if not (10 * 60 + 30 <= mins < 15 * 60):
                    continue

                slice_df = pd.concat([df_pre, df_day.iloc[:i + 1]])
                if len(slice_df) < 30:
                    continue

                try:
                    result = generate_signal(slice_df, sym)
                    if in_trade or result.signal == 'WAIT':
                        continue
                    if result.confidence < min_conf or result.rr < 1.5:
                        continue

                    d = signal_to_dict(result)

                    # ── REAL regime replay (no more faking) ──
                    # Compute the actual Nifty tide + choppiness as of THIS candle,
                    # then apply the same regime filter the live scan uses.
                    regime = regime_as_of(ts)
                    regime_check = apply_regime_filter(result.signal, result.confidence, regime)
                    # Use the regime-adjusted confidence, exactly like the live scan
                    adj_conf = regime_check.get('adjusted_confidence', result.confidence)
                    d['regime']       = regime
                    d['regime_check'] = regime_check

                    vol_ratio = d.get('indicators', {}).get('vol_ratio', 1.0)
                    has_tier1 = d.get('has_tier1_pattern', False)

                    # Re-check confidence floor AFTER regime adjustment (live does this too)
                    if adj_conf < min_conf:
                        continue

                    # Simulate stability tier (backtest can't replay 30-min flip history;
                    # approximate from strength of the setup)
                    if has_tier1 and adj_conf >= 80 and vol_ratio >= 1.5:
                        sim_tier = 'INSTANT'
                    else:
                        sim_tier = 'CONFIRMED'

                    from signal_history import _quality_checks
                    # Convert candle timestamp to a datetime for the time hard-stop
                    try:
                        candle_dt = ts.to_pydatetime() if hasattr(ts, 'to_pydatetime') else ts
                    except Exception:
                        candle_dt = None
                    qc = _quality_checks(result.signal, adj_conf, result.rr,
                                         sim_tier, has_tier1, vol_ratio, d,
                                         candle_dt=candle_dt)

                    if not qc['is_quality_trade']:
                        continue  # ← quality filter drops this signal

                    in_trade = True
                    t_entry  = result.entry
                    t_sl     = result.sl
                    t_t1     = result.t1
                    t_t2     = result.t2
                    t_sig    = result.signal
                    t_time   = str(ts)[:16]
                    t_conf   = adj_conf
                    t_rr     = result.rr
                    t_qscore = qc['quality_score']
                    t_hard   = qc['hard_stops']
                    t_qual   = qc['quality_checks']
                except Exception:
                    pass

            # Force-close at EOD
            if in_trade and len(df_day):
                ep  = float(df_day.iloc[-1].Close)
                pnl = (ep - t_entry) / t_entry * 100 if t_sig == 'BUY' else (t_entry - ep) / t_entry * 100
                trades.append(_mk_qt(sym, t_sig, t_time, str(df_day.index[-1])[:16],
                    t_entry, t_sl, t_t1, ep, t_conf, t_rr,
                    'WIN' if pnl > 0 else 'LOSS', t_qscore, t_hard, t_qual, eod=True))
            return trades
        except Exception as e:
            print(f"[QBT] {sym}: {e}")
            return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futures = [ex.submit(bt_one, s) for s in syms]
        for fut in concurrent.futures.as_completed(futures):
            try:
                all_trades.extend(fut.result(timeout=30))
            except:
                pass

    wins   = [t for t in all_trades if t['outcome'] == 'WIN']
    losses = [t for t in all_trades if t['outcome'] == 'LOSS']
    total  = len(all_trades)
    wr     = round(len(wins) / total * 100, 1) if total else 0
    avg_rr = round(sum(t['rr'] for t in all_trades) / total, 2) if total else 0
    avg_pnl = round(sum(t['pnl_pct'] for t in all_trades) / total, 2) if total else 0
    exp    = round((len(wins) / total * avg_rr - len(losses) / total * 1), 2) if total else 0

    # Buckets by quality score
    def qbucket(score):
        b  = [t for t in all_trades if t['quality_score'] == score]
        bw = [t for t in b if t['outcome'] == 'WIN']
        return {'trades': len(b), 'wins': len(bw),
                'win_rate': round(len(bw) / len(b) * 100, 1) if b else 0}

    # Verdict — judged on EXPECTANCY (the metric that actually decides profit),
    # not win rate. With R:R ~1.8 you only need ~36% wins to break even, so a
    # 40% win rate is slightly positive, not "no edge". Costs are NOT modelled.
    verdict = ''
    if total < 5:
        verdict = '⚠️ Too few trades to judge. Use more symbols or another date (need 5+).'
    elif exp >= 0.30:
        verdict = (f'✅ POSITIVE EDGE (+{exp}R/trade) — promising, but costs aren\'t modelled. '
                   'Confirm with forward paper-trading before trusting it.')
    elif exp > 0.10:
        verdict = (f'⚡ SMALL POSITIVE EDGE (+{exp}R/trade) — thin. Real brokerage/slippage '
                   'could erase this. Treat as break-even until forward-tested.')
    elif exp > 0:
        verdict = (f'➖ MARGINAL (+{exp}R/trade) — basically break-even on paper, likely '
                   'negative after costs. Not a reliable edge.')
    else:
        verdict = f'❌ NEGATIVE EXPECTANCY ({exp}R/trade) on this date — no edge here.'

    if total >= 5:
        verdict += f'  [Win rate {wr}% at {avg_rr} R:R — breakeven needs ~{round(100/(1+avg_rr),0):.0f}%.]'

    return jsonify({
        'date':   date_str,
        'trades': all_trades,
        'summary': {
            'total_trades': total,
            'wins':    len(wins),
            'losses':  len(losses),
            'win_rate': wr,
            'avg_rr':   avg_rr,
            'avg_pnl':  avg_pnl,
            'expectancy': exp,
            'verdict':   verdict,
        },
        'quality_buckets': {
            'perfect_6': qbucket(6),
            'good_5':    qbucket(5),
        },
        'note': ('Backtest now replays the REAL Nifty regime (tide + choppiness) '
                 'point-in-time for each candle. Stability tier is still approximated '
                 '(30-min flip history can\'t be replayed). Closest test yet to live behaviour.')
    })


def _mk_qt(sym, sig, et, xt, entry, sl, t1, exit_p, conf, rr, outcome,
           qscore=0, hard=None, qual=None, eod=False):
    pnl = (exit_p - entry) / entry * 100 if sig == 'BUY' else (entry - exit_p) / entry * 100
    return {
        'symbol':        sym,
        'signal':        sig,
        'entry_time':    et,
        'exit_time':     xt,
        'entry':         round(entry, 2),
        'sl':            round(sl, 2),
        't1':            round(t1, 2),
        'exit_price':    round(exit_p, 2),
        'confidence':    conf,
        'rr':            round(rr, 2),
        'pnl_pct':       round(pnl, 2),
        'outcome':       outcome,
        'eod_close':     eod,
        'quality_score': qscore,
        'hard_stops':    hard or [],
        'quality_checks': qual or [],
    }


# ── S/R Levels (v2.5) ── paste into app.py before @app.route('/api/market_regime')
# Requires: from levels import compute_levels, proximity_alert

@app.route('/api/nifty_levels')
def api_nifty_levels():
    """Nifty 50 support/resistance using confluence of daily+hourly pivots,
    swings, and round numbers. Includes a proximity alert for current price."""
    try:
        # Current Nifty price + intraday for nearest swings
        df5, _    = get_historical_candles('NIFTY', '5m')
        cur = float(df5['Close'].iloc[-1]) if df5 is not None and len(df5) else 0

        # Daily candles (last ~40 trading days)
        from datetime import datetime as _dt, timedelta as _td
        d_from = (_dt.now() - _td(days=80)).strftime('%Y-%m-%d')
        d_to   = _dt.now().strftime('%Y-%m-%d')
        daily, _  = get_historical_candles('NIFTY', '1d', from_date=d_from, to_date=d_to)

        # Hourly candles (last ~10 days)
        h_from = (_dt.now() - _td(days=12)).strftime('%Y-%m-%d')
        hourly, _ = get_historical_candles('NIFTY', '1h', from_date=h_from, to_date=d_to)

        if cur == 0 and daily is not None and len(daily):
            cur = float(daily['Close'].iloc[-1])

        levels = compute_levels(cur, daily_df=daily, hourly_df=hourly, intraday_df=df5)
        alert  = proximity_alert(cur, levels)

        # Also report current Nifty trend so the user knows direction context
        regime = get_market_regime(get_historical_candles)

        return jsonify({
            'levels': levels,
            'alert':  alert,
            'nifty_trend': regime.get('trend'),
            'nifty_condition': regime.get('condition'),
            'timestamp': datetime.now().isoformat(),
        })
    except Exception as e:
        return jsonify({'error': str(e), 'levels': None}), 200


@app.route('/api/symbol_levels')
def api_symbol_levels():
    """S/R levels for a specific stock (used on Quality Trades cards)."""
    sym = request.args.get('symbol', '').upper()
    if not sym:
        return jsonify({'error': 'symbol required'}), 400
    try:
        df5, _    = get_historical_candles(sym, '5m')
        cur = float(df5['Close'].iloc[-1]) if df5 is not None and len(df5) else 0

        from datetime import datetime as _dt, timedelta as _td
        d_from = (_dt.now() - _td(days=80)).strftime('%Y-%m-%d')
        d_to   = _dt.now().strftime('%Y-%m-%d')
        daily, _  = get_historical_candles(sym, '1d', from_date=d_from, to_date=d_to)
        h_from = (_dt.now() - _td(days=12)).strftime('%Y-%m-%d')
        hourly, _ = get_historical_candles(sym, '1h', from_date=h_from, to_date=d_to)

        if cur == 0 and daily is not None and len(daily):
            cur = float(daily['Close'].iloc[-1])

        levels = compute_levels(cur, daily_df=daily, hourly_df=hourly, intraday_df=df5)
        alert  = proximity_alert(cur, levels)
        return jsonify({'symbol': sym, 'levels': levels, 'alert': alert})
    except Exception as e:
        return jsonify({'error': str(e), 'symbol': sym, 'levels': None}), 200


@app.route('/api/market_regime')
def api_market_regime():
    """Get current Nifty market regime (trend + strength)."""
    return jsonify(get_market_regime(get_historical_candles))

@app.route('/api/calibration')
def api_calibration():
    """Get self-learning confidence calibration from accumulated track record."""
    return jsonify(get_calibration())

@app.route('/api/track_record/save', methods=['POST'])
def api_save_track():
    """Explicitly save today's EOD into permanent track record."""
    trades = get_star_trades(limit=200)
    if not trades:
        return jsonify({'ok': False, 'error': 'No trades to save today'})
    result = analyze_star_trades(trades, get_historical_candles)
    cal = record_eod(result)
    return jsonify({'ok': True, 'calibration': cal,
                    'message': f"Saved {result['overall']['total_trades']} trades to track record"})

@app.route('/api/signal_history')
def api_signal_history():
    sym = request.args.get('symbol','').upper()
    if not sym:
        return jsonify({'error':'symbol required'}), 400
    return jsonify({
        'symbol': sym,
        'history': get_history(sym, minutes=int(request.args.get('minutes',30))),
    })

# ── Nifty 50 scanner ──
@app.route('/api/scan')
def api_scan():
    interval = request.args.get('interval','5m')
    results = []
    errors  = []

    def scan_one(sym):
        try:
            df, source = get_historical_candles(sym, interval)
            if df is None or len(df) < 20:
                return None
            r = generate_signal(df, sym, source)
            d = signal_to_dict(r)
            d['source'] = source
            return d
        except:
            return None

    # Parallel fetch — 8 at a time
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(scan_one, s): s for s in NIFTY50_LIST}
        for fut in concurrent.futures.as_completed(futures):
            sym = futures[fut]
            try:
                r = fut.result(timeout=25)
                if r: results.append(r)
                else: errors.append(sym)
            except:
                errors.append(sym)

    # Sort: BUY/SHORT by confidence×rr, WAIT last
    def rank(r):
        if r['signal'] in ('BUY','SHORT'):
            return (-(r['confidence'] * r['rr']), -r['confidence'])
        return (999, 0)
    results.sort(key=rank)

    return jsonify({
        'results': results, 'errors': errors,
        'timestamp': datetime.now().isoformat(),
        'total': len(results)
    })

# ── Live quotes (ticker bar) ──
@app.route('/api/quotes')
def api_quotes():
    syms_param = request.args.get('symbols','')
    syms = [s.strip().upper() for s in syms_param.split(',') if s.strip()] if syms_param else NIFTY50_LIST[:10]
    try:
        quotes = get_batch_quotes(syms)
        # Fill missing with Yahoo
        for sym in syms:
            if sym not in quotes or not quotes[sym].get('price'):
                try:
                    import yfinance as yf
                    t = yf.Ticker(sym+'.NS')
                    hist = t.history(period='2d',interval='1d',auto_adjust=True,timeout=5)
                    if len(hist) >= 2:
                        last = hist.iloc[-1]; prev = hist.iloc[-2]
                        chg = (last.Close-prev.Close)/prev.Close*100
                        quotes[sym] = {'price':round(float(last.Close),2),
                                       'change_pct':round(chg,2),'volume':int(last.Volume)}
                except: pass
        return jsonify(quotes)
    except Exception as e:
        return jsonify({}), 500

# ── Backtest ──
@app.route('/api/backtest')
def api_backtest():
    date_str = request.args.get('date','2026-04-10')
    syms_raw = request.args.get('symbols','')
    min_conf = int(request.args.get('min_conf', 65))
    syms = [s.strip().upper() for s in syms_raw.split(',') if s.strip()] if syms_raw else NIFTY50_LIST[:15]

    # Validate date is within last 60 days (Yahoo Finance limit)
    try:
        target_dt = datetime.strptime(date_str, '%Y-%m-%d')
        days_ago = (datetime.now() - target_dt).days
        if days_ago > 58:
            cutoff = (datetime.now() - timedelta(days=55)).strftime('%Y-%m-%d')
            return jsonify({
                'error': f'Date {date_str} is {days_ago} days ago — too old for 5m data (max 58 days). '
                         f'Use a date after {cutoff}.',
                'trades': [], 'summary': {'total_trades':0,'wins':0,'losses':0,'win_rate':0,
                    'avg_rr':0,'avg_pnl':0,'expectancy':0},
                'confidence_buckets': {
                    'high_75plus':{'trades':0,'wins':0,'win_rate':0},
                    'med_65_75':{'trades':0,'wins':0,'win_rate':0},
                    'low_below65':{'trades':0,'wins':0,'win_rate':0}
                },
                'date_warning': f'Please use a date within the last 58 days. Suggested: {cutoff}'
            })
    except ValueError:
        return jsonify({'error': f'Invalid date format: {date_str}. Use YYYY-MM-DD'}), 400

    all_trades = []

    def bt_one(sym):
        try:
            # Fetch 10 days ending on date for indicator warmup
            target = datetime.strptime(date_str,'%Y-%m-%d')
            start  = (target - timedelta(days=14)).strftime('%Y-%m-%d')
            end    = date_str

            df_all, _ = get_historical_candles(sym, '5m', from_date=start, to_date=end)
            if df_all is None or len(df_all) < 40:
                return []

            # Filter target day
            target_date = target.date()
            if hasattr(df_all.index[0],'date'):
                df_day = df_all[df_all.index.date == target_date]
                df_pre = df_all[df_all.index.date < target_date]
            else:
                df_day = df_all.tail(78)
                df_pre = df_all.iloc[:-78]

            if len(df_day) < 15:
                return []

            trades = []
            in_trade = False
            t_entry = t_sl = t_t1 = t_t2 = 0.0
            t_sig = t_time = ''; t_conf = t_rr = 0

            for i, (ts, row) in enumerate(df_day.iterrows()):
                h = ts.hour if hasattr(ts,'hour') else 11
                m = ts.minute if hasattr(ts,'minute') else 0
                mins = h*60+m

                # Check open trade every candle
                if in_trade:
                    if t_sig == 'BUY':
                        if row.Low <= t_sl:
                            trades.append(_mk_trade(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_sl, t_conf, t_rr, 'LOSS'))
                            in_trade = False
                        elif row.High >= t_t1:
                            trades.append(_mk_trade(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_t1, t_conf, t_rr, 'WIN'))
                            in_trade = False
                    else:
                        if row.High >= t_sl:
                            trades.append(_mk_trade(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_sl, t_conf, t_rr, 'LOSS'))
                            in_trade = False
                        elif row.Low <= t_t1:
                            trades.append(_mk_trade(sym, t_sig, t_time, str(ts)[:16],
                                t_entry, t_sl, t_t1, t_t1, t_conf, t_rr, 'WIN'))
                            in_trade = False

                # Only signal check every 3rd candle, 10:30-14:00 IST
                if i % 3 != 0: continue
                if not (10*60+30 <= mins <= 14*60): continue

                slice_df = pd.concat([df_pre, df_day.iloc[:i+1]])
                if len(slice_df) < 30: continue

                try:
                    result = generate_signal(slice_df, sym)
                    if (not in_trade and result.signal != 'WAIT'
                            and result.confidence >= min_conf and result.rr >= 1.5):
                        in_trade = True
                        t_entry  = result.entry
                        t_sl     = result.sl
                        t_t1     = result.t1
                        t_t2     = result.t2
                        t_sig    = result.signal
                        t_time   = str(ts)[:16]
                        t_conf   = result.confidence
                        t_rr     = result.rr
                except: pass

            # Force-close open trade at EOD
            if in_trade and len(df_day):
                ep = float(df_day.iloc[-1].Close)
                pnl = (ep-t_entry)/t_entry*100 if t_sig=='BUY' else (t_entry-ep)/t_entry*100
                trades.append(_mk_trade(sym, t_sig, t_time, str(df_day.index[-1])[:16],
                    t_entry, t_sl, t_t1, ep, t_conf, t_rr, 'WIN' if pnl>0 else 'LOSS', eod=True))
            return trades
        except Exception as e:
            print(f"[BT] {sym}: {e}")
            return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futures = [ex.submit(bt_one, s) for s in syms]
        for fut in concurrent.futures.as_completed(futures):
            try: all_trades.extend(fut.result(timeout=30))
            except: pass

    # Stats
    wins   = [t for t in all_trades if t['outcome']=='WIN']
    losses = [t for t in all_trades if t['outcome']=='LOSS']
    total  = len(all_trades)
    wr     = round(len(wins)/total*100,1) if total else 0
    avg_rr = round(sum(t['rr'] for t in all_trades)/total,2) if total else 0
    avg_pnl= round(sum(t['pnl_pct'] for t in all_trades)/total,2) if total else 0
    exp    = round((len(wins)/total*avg_rr - len(losses)/total*1),2) if total else 0

    # Confidence buckets
    def bucket(lo, hi):
        b = [t for t in all_trades if lo <= t['confidence'] < hi]
        bw= [t for t in b if t['outcome']=='WIN']
        return {'trades':len(b),'wins':len(bw),
                'win_rate':round(len(bw)/len(b)*100,1) if b else 0}

    return jsonify({
        'date': date_str, 'trades': all_trades,
        'summary': {
            'total_trades':total,'wins':len(wins),'losses':len(losses),
            'win_rate':wr,'avg_rr':avg_rr,'avg_pnl':avg_pnl,'expectancy':exp,
        },
        'confidence_buckets': {
            'high_75plus':  bucket(75,100),
            'med_65_75':    bucket(65,75),
            'low_below65':  bucket(0,65),
        }
    })

def _mk_trade(sym, sig, et, xt, entry, sl, t1, exit_p, conf, rr, outcome, eod=False):
    pnl = (exit_p-entry)/entry*100 if sig=='BUY' else (entry-exit_p)/entry*100
    return {
        'symbol':sym,'signal':sig,'entry_time':et,'exit_time':xt,
        'entry':round(entry,2),'sl':round(sl,2),'t1':round(t1,2),
        'exit_price':round(exit_p,2),'confidence':conf,'rr':round(rr,2),
        'pnl_pct':round(pnl,2),'outcome':outcome,'eod_close':eod,
    }

if __name__ == '__main__':
    print("\n" + "═"*55)
    print("  NSE INTRADAY SIGNAL ENGINE v2")
    print("  Upstox Live + Expert Pattern+Indicator Strategy")
    print("═"*55)
    status = check_token()
    print(f"  Data: {status['status']}")
    print(f"  → Open: http://localhost:5000")
    print(f"  → Ctrl+C to stop")
    print("═"*55 + "\n")
    app.run(debug=False, host='0.0.0.0', port=5000)
