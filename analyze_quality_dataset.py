"""
analyze_quality_dataset.py — Find what separates WINNING quality trades from
LOSING ones, the disciplined (anti-overfitting) way.

PRINCIPLES (why this won't lie to you):
  1. ONE variable at a time — never combinations. Combinations of 15 variables on
     a few hundred trades will ALWAYS find a fake pattern. Single splits are honest.
  2. Every split shows SAMPLE SIZE (n). A 90% win rate on n=4 is noise, not edge.
  3. Findings are FLAGGED: 'likely real' only if the gap is large AND n is decent
     AND there's a plausible mechanism. Otherwise 'probably noise'.
  4. We compare each factor's win rate to the BASELINE win rate. A factor only
     matters if it beats baseline by a meaningful margin on enough trades.

This does NOT prove an edge. It generates HYPOTHESES to test forward on NEW data.

USAGE:  python analyze_quality_dataset.py
"""

import json
from collections import defaultdict

MIN_N = 20   # below this, a bucket is treated as too small to trust


def load():
    with open('quality_dataset.json') as f:
        return json.load(f)


def winrate(rows):
    if not rows: return 0.0
    return sum(1 for r in rows if r.get('won')) / len(rows) * 100


def expectancy(rows):
    if not rows: return 0.0
    return sum(r.get('pnl_pct', 0) for r in rows) / len(rows)


def bucket_numeric(rows, field, edges, labels):
    """Split rows into buckets by a numeric field."""
    out = defaultdict(list)
    for r in rows:
        v = r.get(field)
        if v is None: continue
        placed = False
        for i, e in enumerate(edges):
            if v < e:
                out[labels[i]].append(r); placed = True; break
        if not placed:
            out[labels[-1]].append(r)
    return out


def bucket_categorical(rows, field):
    out = defaultdict(list)
    for r in rows:
        v = r.get(field)
        if v is None: v = '(none)'
        out[str(v)].append(r)
    return out


def report_split(title, buckets, baseline_wr, baseline_n):
    print(f"\n── {title} ──")
    print(f"   {'bucket':<22} {'n':>5} {'win%':>7} {'avgPnL':>8}   verdict")
    # Sort buckets by win rate desc
    items = sorted(buckets.items(), key=lambda kv: -winrate(kv[1]))
    for name, rows in items:
        n = len(rows)
        wr = winrate(rows)
        ex = expectancy(rows)
        gap = wr - baseline_wr
        if n < MIN_N:
            verdict = f"too few (n<{MIN_N}) — ignore"
        elif abs(gap) < 6:
            verdict = "~baseline (no signal)"
        elif gap >= 6:
            verdict = f"↑ +{gap:.0f}pts — worth testing"
        else:
            verdict = f"↓ {gap:.0f}pts — worth avoiding"
        print(f"   {name:<22} {n:>5} {wr:>6.1f}% {ex:>+7.2f}%   {verdict}")


def main():
    data = load()
    rows = data['trades']
    n = len(rows)
    if n == 0:
        print("No trades in dataset. Run collect_quality_dataset.py first.")
        return

    base_wr = winrate(rows)
    base_ex = expectancy(rows)

    print("="*64)
    print(f"QUALITY TRADE WIN/LOSS ANALYSIS — {n} trades")
    print(f"Range: {data.get('range')}  |  min_conf: {data.get('min_conf')}")
    print(f"BASELINE: {base_wr:.1f}% win rate, {base_ex:+.3f}% avg PnL")
    print("="*64)

    # Data-quality warning
    yahoo_days = [d for d in data.get('day_log', []) if 'yahoo' in str(d.get('main_source'))]
    if yahoo_days:
        print(f"\n⚠️ {len(yahoo_days)} day(s) used Yahoo fallback data (less reliable). "
              f"Findings driven by those days are weaker.")

    if n < 100:
        print(f"\n⚠️ Only {n} trades. This is a SMALL sample — treat every finding as "
              f"a weak hypothesis, not a conclusion. Need 200+ for any confidence.")

    # ── One variable at a time ──

    report_split("Nifty CONDITION at entry",
                 bucket_categorical(rows, 'nifty_condition'), base_wr, n)

    report_split("Nifty TREND vs trade direction (aligned?)",
                 bucket_categorical(rows, 'aligned'), base_wr, n)

    report_split("Nifty ADX (trend strength) at entry",
                 bucket_numeric(rows, 'nifty_adx', [20, 25, 30],
                                ['<20 weak','20-25','25-30','30+ strong']), base_wr, n)

    report_split("Nifty CHOPPINESS at entry",
                 bucket_numeric(rows, 'nifty_chop', [40, 50, 61],
                                ['<40 trending','40-50','50-61','61+ choppy']), base_wr, n)

    report_split("Time of day (entry)",
                 bucket_categorical(rows, 'time_bucket'), base_wr, n)

    report_split("Entry VOLUME ratio",
                 bucket_numeric(rows, 'vol_ratio', [1.0, 1.5, 2.0],
                                ['<1.0 low','1.0-1.5','1.5-2.0','2.0+ high']), base_wr, n)

    report_split("Stock ADX at entry",
                 bucket_numeric(rows, 'stock_adx', [20, 25, 30],
                                ['<20','20-25','25-30','30+']), base_wr, n)

    report_split("Confidence",
                 bucket_numeric(rows, 'confidence', [75, 85, 95],
                                ['70-75','75-85','85-95','95+']), base_wr, n)

    report_split("R:R",
                 bucket_numeric(rows, 'rr', [1.7, 1.9],
                                ['1.5-1.7','1.7-1.9','1.9+']), base_wr, n)

    report_split("Quality score",
                 bucket_categorical(rows, 'quality_score'), base_wr, n)

    report_split("Direction (BUY vs SHORT)",
                 bucket_categorical(rows, 'signal'), base_wr, n)

    report_split("Tier",
                 bucket_categorical(rows, 'tier'), base_wr, n)

    # ── Pattern & conviction features ──
    report_split("Number of patterns detected",
                 bucket_categorical(rows, 'pattern_count'), base_wr, n)

    report_split("Tier-1 pattern count",
                 bucket_categorical(rows, 'tier1_count'), base_wr, n)

    report_split("Score gap (bull vs bear conviction)",
                 bucket_numeric(rows, 'score_gap', [30, 60, 100],
                                ['<30 weak','30-60','60-100','100+ strong']), base_wr, n)

    report_split("RSI at entry",
                 bucket_numeric(rows, 'rsi', [40, 50, 60, 70],
                                ['<40','40-50','50-60','60-70','70+']), base_wr, n)

    report_split("Stochastic K at entry",
                 bucket_numeric(rows, 'stoch_k', [30, 50, 70],
                                ['<30 oversold','30-50','50-70','70+ overbought']), base_wr, n)

    report_split("Price vs VWAP (entry - vwap)",
                 bucket_numeric(rows, 'price_vs_vwap', [-0.01, 0, 0.01],
                                ['below','~at(-)','~at(+)','above']), base_wr, n)

    report_split("OBV slope (volume trend)",
                 bucket_numeric(rows, 'obv_slope', [-0.05, 0, 0.05],
                                ['falling','flat-','flat+','rising']), base_wr, n)

    report_split("Nearest resistance distance % (for BUY: room to target)",
                 bucket_numeric(rows, 'stock_res_dist', [0.3, 0.6, 1.0],
                                ['<0.3% tight','0.3-0.6%','0.6-1.0%','1.0%+ room']), base_wr, n)

    # ── Top primary patterns by win rate (only buckets with enough n) ──
    print("\n── Primary pattern (only n>=15 shown) ──")
    print(f"   {'pattern':<42} {'n':>4} {'win%':>7}")
    pat_buckets = bucket_categorical(rows, 'primary_pattern')
    for name, prows in sorted(pat_buckets.items(), key=lambda kv: -winrate(kv[1])):
        if len(prows) >= 15:
            print(f"   {name[:42]:<42} {len(prows):>4} {winrate(prows):>6.1f}%")

    print("\n" + "="*64)
    print("HOW TO READ THIS:")
    print("  • '↑ worth testing' = this factor's win rate beat baseline by 6+ pts")
    print("    on a decent sample. It's a HYPOTHESIS — test it on NEW data before")
    print("    trusting it. Do NOT just stack all the '↑' factors together (that's")
    print("    overfitting).")
    print("  • Pick the 1-2 strongest, most PLAUSIBLE findings, add as an optional")
    print("    filter, and forward paper-trade to see if the edge holds.")
    print("  • If nothing beats baseline meaningfully, that's a real answer too:")
    print("    the quality filter may already be as good as it gets, and the win/")
    print("    loss split is mostly noise/variance.")
    print("="*64)


if __name__ == '__main__':
    main()
