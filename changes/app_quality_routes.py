# ── Quality Trades (v2.4) ──

@app.route('/api/quality_trades')
def api_quality_trades():
    """Return today's quality trade log."""
    return jsonify({
        'trades': get_quality_trades(limit=200),
        'stats':  get_stats(),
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


