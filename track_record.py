"""
track_record.py — Self-Learning Confidence Calibration

Accumulates EOD results day-by-day into a permanent file (track_record.json).
After enough trades, computes YOUR actual win rate per confidence band / tier,
and recommends which signals to trust vs hide.

This is honest bookkeeping, NOT AI prediction. It simply counts:
  "Of my 90%+ confidence calls, how many actually won?"

Auto-filtering kicks in only after MIN_SAMPLE trades per band (avoids fooling
yourself with small samples).
"""

import os, json
from datetime import datetime
from typing import Dict, List, Optional

RECORD_FILE = os.path.join(os.environ.get('DATA_DIR', os.path.dirname(__file__)), 'track_record.json')

# Need at least this many trades in a band before trusting its win rate
MIN_SAMPLE = 20
# A band must win at least this % to be "trusted" (auto-shown)
TRUST_THRESHOLD = 52.0


def _load() -> dict:
    """Load the permanent track record."""
    if os.path.exists(RECORD_FILE):
        try:
            return json.load(open(RECORD_FILE))
        except Exception:
            pass
    return {'days': {}, 'created': datetime.now().isoformat()}


def _save(data: dict):
    try:
        with open(RECORD_FILE, 'w') as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"[TrackRecord] save error: {e}")


def record_eod(eod_result: dict) -> dict:
    """
    Append today's EOD analysis to the permanent track record.
    Called once per day (when user runs EOD report).
    Idempotent — re-running same day overwrites that day's entry.
    """
    data = _load()
    today = datetime.now().strftime('%Y-%m-%d')

    # Extract per-trade outcomes for granular storage
    trades = eod_result.get('trades', [])
    closed = [t for t in trades if t.get('outcome') in ('WIN', 'WIN_T2', 'LOSS', 'TIMEOUT')]

    # Store compact per-trade records (only what we need for calibration)
    day_trades = []
    for t in closed:
        day_trades.append({
            'symbol': t.get('symbol'),
            'signal': t.get('signal'),
            'tier': t.get('tier'),
            'confidence': t.get('confidence', 0),
            'rr': t.get('rr', 0),
            'outcome': t.get('outcome'),
            'won': t.get('outcome') in ('WIN', 'WIN_T2'),
            'pnl_pct': t.get('pnl_pct', 0),
        })

    data['days'][today] = {
        'date': today,
        'recorded_at': datetime.now().isoformat(),
        'trades': day_trades,
        'summary': eod_result.get('overall', {}),
    }
    _save(data)
    return get_calibration()


def get_calibration() -> dict:
    """
    Compute YOUR actual win rates across all recorded days.
    Returns calibration data + recommendations.
    """
    data = _load()
    days = data.get('days', {})

    # Flatten all trades across all days
    all_trades = []
    for day in days.values():
        all_trades.extend(day.get('trades', []))

    total_days = len(days)
    total_trades = len(all_trades)

    if total_trades == 0:
        return {
            'has_data': False,
            'total_days': 0,
            'total_trades': 0,
            'message': 'No track record yet. Run EOD Report at end of each trading day to build history.',
            'by_confidence': {}, 'by_tier': {}, 'by_signal': {},
            'recommendations': [],
        }

    # ── Calibrate by confidence band ──
    conf_bands = {'70-80': [], '80-90': [], '90-100': []}
    for t in all_trades:
        c = t.get('confidence', 0)
        if c < 80: conf_bands['70-80'].append(t)
        elif c < 90: conf_bands['80-90'].append(t)
        else: conf_bands['90-100'].append(t)

    by_confidence = {band: _calc(trades) for band, trades in conf_bands.items() if trades}

    # ── Calibrate by tier ──
    tier_groups = {}
    for t in all_trades:
        tier_groups.setdefault(t.get('tier', 'unknown'), []).append(t)
    by_tier = {tier: _calc(trades) for tier, trades in tier_groups.items()}

    # ── Calibrate by signal direction ──
    sig_groups = {'BUY': [], 'SHORT': []}
    for t in all_trades:
        sig_groups.setdefault(t.get('signal', 'unknown'), []).append(t)
    by_signal = {sig: _calc(trades) for sig, trades in sig_groups.items() if trades}

    # ── Generate recommendations ──
    recommendations = _make_recommendations(by_confidence, by_tier, by_signal)

    # Overall stats
    wins = sum(1 for t in all_trades if t['won'])
    overall_wr = round(wins / total_trades * 100, 1)
    total_pnl = round(sum(t.get('pnl_pct', 0) for t in all_trades), 2)

    return {
        'has_data': True,
        'total_days': total_days,
        'total_trades': total_trades,
        'overall_win_rate': overall_wr,
        'total_pnl_pct': total_pnl,
        'min_sample': MIN_SAMPLE,
        'trust_threshold': TRUST_THRESHOLD,
        'by_confidence': by_confidence,
        'by_tier': by_tier,
        'by_signal': by_signal,
        'recommendations': recommendations,
        'date_range': f"{min(days.keys())} to {max(days.keys())}" if days else '',
    }


def _calc(trades: list) -> dict:
    """Win rate + reliability flag for a group of trades."""
    n = len(trades)
    if n == 0:
        return {'count': 0, 'wins': 0, 'win_rate': 0, 'avg_pnl': 0,
                'reliable': False, 'verdict': 'no data'}
    wins = sum(1 for t in trades if t['won'])
    wr = round(wins / n * 100, 1)
    avg_pnl = round(sum(t.get('pnl_pct', 0) for t in trades) / n, 2)
    reliable = n >= MIN_SAMPLE

    if not reliable:
        verdict = f'building ({n}/{MIN_SAMPLE} trades)'
    elif wr >= TRUST_THRESHOLD:
        verdict = 'TRUSTED ✅'
    else:
        verdict = 'UNDERPERFORMING 🚫'

    return {
        'count': n, 'wins': wins, 'losses': n - wins,
        'win_rate': wr, 'avg_pnl': avg_pnl,
        'reliable': reliable, 'verdict': verdict,
        'trusted': reliable and wr >= TRUST_THRESHOLD,
    }


def _make_recommendations(by_conf: dict, by_tier: dict, by_signal: dict) -> list:
    """Plain-English recommendations from calibration data."""
    recs = []

    # Confidence band recommendations
    for band, stats in by_conf.items():
        if not stats['reliable']:
            continue
        if stats['trusted']:
            recs.append({
                'type': 'trust', 'category': 'confidence',
                'text': f"✅ Your {band}% confidence signals win {stats['win_rate']}% "
                        f"({stats['wins']}/{stats['count']}) — TRUST these.",
            })
        else:
            recs.append({
                'type': 'avoid', 'category': 'confidence',
                'text': f"🚫 Your {band}% confidence signals only win {stats['win_rate']}% "
                        f"({stats['wins']}/{stats['count']}) — consider SKIPPING these.",
            })

    # Tier recommendations
    for tier, stats in by_tier.items():
        if not stats['reliable']:
            continue
        if stats['trusted']:
            recs.append({
                'type': 'trust', 'category': 'tier',
                'text': f"✅ {tier} tier wins {stats['win_rate']}% — prioritize these.",
            })
        else:
            recs.append({
                'type': 'avoid', 'category': 'tier',
                'text': f"🚫 {tier} tier only wins {stats['win_rate']}% — be cautious.",
            })

    # Signal direction
    for sig, stats in by_signal.items():
        if not stats['reliable']:
            continue
        if not stats['trusted']:
            recs.append({
                'type': 'avoid', 'category': 'signal',
                'text': f"⚠️ Your {sig} signals win only {stats['win_rate']}% — "
                        f"market may favor the other direction.",
            })

    if not recs:
        recs.append({
            'type': 'info', 'category': 'general',
            'text': f"📊 Keep trading to build data. Need {MIN_SAMPLE}+ trades per "
                    f"band before reliable recommendations appear.",
        })

    return recs


def get_trusted_bands() -> dict:
    """
    Return which confidence bands / tiers are currently trusted.
    Used by the live scanner to optionally filter signals.
    """
    cal = get_calibration()
    if not cal['has_data']:
        return {'filtering_active': False, 'trusted_conf_bands': [], 'trusted_tiers': []}

    trusted_conf = [b for b, s in cal['by_confidence'].items() if s.get('trusted')]
    trusted_tiers = [t for t, s in cal['by_tier'].items() if s.get('trusted')]
    # Filtering only active once we have at least one reliable band
    any_reliable = any(s.get('reliable') for s in cal['by_confidence'].values())

    return {
        'filtering_active': any_reliable,
        'trusted_conf_bands': trusted_conf,
        'trusted_tiers': trusted_tiers,
    }


def reset_track_record():
    """Clear all history (for testing or fresh start)."""
    if os.path.exists(RECORD_FILE):
        os.remove(RECORD_FILE)
