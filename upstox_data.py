"""
upstox_data.py — Upstox Data Feed (Historical + Live)

Uses the access token from upstox_token.json.
Provides:
  - Historical 5m candles (last N days)
  - Historical candles for any date range (backtest)
  - Live quote (current price)
  - Nifty 50 batch quotes

Upstox API v2 docs: https://upstox.com/developer/api-documentation/
"""

import json, os, time
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Optional, Tuple
import concurrent.futures

TOKEN_FILE = os.path.join(os.path.dirname(__file__), 'upstox_token.json')

# ── Nifty 50 instrument keys (NSE_EQ|ISIN format) ──
NIFTY50_KEYS = {
    'RELIANCE':   'NSE_EQ|INE002A01018',
    'TCS':        'NSE_EQ|INE467B01029',
    'HDFCBANK':   'NSE_EQ|INE040A01034',
    'INFY':       'NSE_EQ|INE009A01021',
    'ICICIBANK':  'NSE_EQ|INE090A01021',
    'HINDUNILVR': 'NSE_EQ|INE030A01027',
    'SBIN':       'NSE_EQ|INE062A01020',
    'BAJFINANCE': 'NSE_EQ|INE296A01024',
    'KOTAKBANK':  'NSE_EQ|INE237A01028',
    'ITC':        'NSE_EQ|INE154A01025',
    'LT':         'NSE_EQ|INE018A01030',
    'AXISBANK':   'NSE_EQ|INE238A01034',
    'ASIANPAINT': 'NSE_EQ|INE021A01026',
    'MARUTI':     'NSE_EQ|INE585B01010',
    'TITAN':      'NSE_EQ|INE280A01028',
    'SUNPHARMA':  'NSE_EQ|INE044A01036',
    'TATAMOTORS': 'NSE_EQ|INE155A01022',
    'WIPRO':      'NSE_EQ|INE075A01022',
    'ULTRACEMCO': 'NSE_EQ|INE481G01011',
    'BAJAJFINSV': 'NSE_EQ|INE918I01026',
    'NTPC':       'NSE_EQ|INE733E01010',
    'POWERGRID':  'NSE_EQ|INE752E01010',
    'ONGC':       'NSE_EQ|INE213A01029',
    'TATASTEEL':  'NSE_EQ|INE081A01020',
    'ADANIPORTS': 'NSE_EQ|INE742F01042',
    'TECHM':      'NSE_EQ|INE669C01036',
    'HCLTECH':    'NSE_EQ|INE860A01027',
    'NESTLEIND':  'NSE_EQ|INE239A01024',
    'CIPLA':      'NSE_EQ|INE059A01026',
    'DRREDDY':    'NSE_EQ|INE089A01023',
    'DIVISLAB':   'NSE_EQ|INE361B01024',
    'GRASIM':     'NSE_EQ|INE047A01021',
    'BRITANNIA':  'NSE_EQ|INE216A01030',
    'EICHERMOT':  'NSE_EQ|INE066A01021',
    'TATACONSUM': 'NSE_EQ|INE192A01025',
    'HEROMOTOCO': 'NSE_EQ|INE158A01026',
    'SHREECEM':   'NSE_EQ|INE070A01015',
    'APOLLOHOSP': 'NSE_EQ|INE437A01024',
    'BPCL':       'NSE_EQ|INE029A01011',
    'COALINDIA':  'NSE_EQ|INE522F01014',
    'HINDALCO':   'NSE_EQ|INE038A01020',
    'JSWSTEEL':   'NSE_EQ|INE019A01038',
    'BAJAJ-AUTO': 'NSE_EQ|INE917I01010',
    'SBILIFE':    'NSE_EQ|INE123W01016',
    'HDFCLIFE':   'NSE_EQ|INE795G01014',
    'INDUSINDBK': 'NSE_EQ|INE095A01012',
    'UPL':        'NSE_EQ|INE628A01036',
    'ADANIENT':   'NSE_EQ|INE423A01024',
    'LTIM':       'NSE_EQ|INE214T01019',
    'VEDL':       'NSE_EQ|INE205A01025',
}

# Additional 50 stocks to make Nifty 100 (Next 50)
NIFTY_NEXT50_KEYS = {
    'ADANIGREEN':  'NSE_EQ|INE364U01010',
    'ADANITRANS':  'NSE_EQ|INE931S01010',
    'AMBUJACEM':   'NSE_EQ|INE079A01024',
    'AUROPHARMA':  'NSE_EQ|INE406A01037',
    'BANDHANBNK':  'NSE_EQ|INE545U01014',
    'BANKBARODA':  'NSE_EQ|INE028A01039',
    'BERGEPAINT':  'NSE_EQ|INE463A01038',
    'BHARTIARTL':  'NSE_EQ|INE397D01024',
    'BIOCON':      'NSE_EQ|INE376G01013',
    'BOSCHLTD':    'NSE_EQ|INE323A01026',
    'CHOLAFIN':    'NSE_EQ|INE121A01024',
    'COLPAL':      'NSE_EQ|INE259A01022',
    'CONCOR':      'NSE_EQ|INE111A01025',
    'DABUR':       'NSE_EQ|INE016A01026',
    'DLF':         'NSE_EQ|INE271C01023',
    'DMART':       'NSE_EQ|INE192R01011',
    'GAIL':        'NSE_EQ|INE129A01019',
    'GODREJCP':    'NSE_EQ|INE102D01028',
    'HAVELLS':     'NSE_EQ|INE176B01034',
    'HDFCAMC':     'NSE_EQ|INE127D01025',
    'ICICIGI':     'NSE_EQ|INE765G01017',
    'ICICIPRULI':  'NSE_EQ|INE726G01019',
    'IGL':         'NSE_EQ|INE203G01027',
    'INDUSTOWER':  'NSE_EQ|INE121J01017',
    'IOC':         'NSE_EQ|INE242A01010',
    'JINDALSTEL':  'NSE_EQ|INE749A01030',
    'JUBLFOOD':    'NSE_EQ|INE797F01020',
    'LICI':        'NSE_EQ|INE0J1Y01017',
    'LUPIN':       'NSE_EQ|INE326A01037',
    'MARICO':      'NSE_EQ|INE196A01026',
    'MFSL':        'NSE_EQ|INE180A01020',
    'MOTHERSON':   'NSE_EQ|INE775A01035',
    'MPHASIS':     'NSE_EQ|INE356A01018',
    'MUTHOOTFIN':  'NSE_EQ|INE414G01012',
    'NAUKRI':      'NSE_EQ|INE663F01024',
    'NMDC':        'NSE_EQ|INE584A01023',
    'OFSS':        'NSE_EQ|INE881D01027',
    'PAGEIND':     'NSE_EQ|INE761H01022',
    'PEL':         'NSE_EQ|INE140A01024',
    'PIDILITIND':  'NSE_EQ|INE318A01026',
    'PIIND':       'NSE_EQ|INE603J01030',
    'PNB':         'NSE_EQ|INE160A01022',
    'SBICARD':     'NSE_EQ|INE018E01016',
    'SIEMENS':     'NSE_EQ|INE003A01024',
    'SRF':         'NSE_EQ|INE647A01010',
    'TORNTPHARM':  'NSE_EQ|INE685A01028',
    'TRENT':       'NSE_EQ|INE849A01020',
    'TVSMOTOR':    'NSE_EQ|INE494B01023',
    'VOLTAS':      'NSE_EQ|INE226A01021',
    'ZYDUSLIFE':   'NSE_EQ|INE010B01027',
}

# Combined Nifty 100
NIFTY100_KEYS = {**NIFTY50_KEYS, **NIFTY_NEXT50_KEYS}

NIFTY50  = list(NIFTY50_KEYS.keys())
NIFTY100 = list(NIFTY100_KEYS.keys())

# Interval mapping: our notation → Upstox notation
INTERVAL_MAP = {
    '1m':  '1minute',
    '5m':  '5minute',
    '15m': '15minute',
    '30m': '30minute',
    '1h':  '60minute',
    '1d':  'day',
}

# ─────────────────────────────────────────────────────────────────
# TOKEN MANAGEMENT
# Supports 3 methods (tried in order):
#   1. upstox_token.json  → { "access_token": "..." }      (Analytics token 1yr OR daily OAuth token)
#   2. upstox_creds.json  → { "api_key": "...", "access_token": "..." }  (saved from UI)
#   3. In-memory token    → set via /api/set_token endpoint from browser UI
# ─────────────────────────────────────────────────────────────────

CREDS_FILE   = os.path.join(os.path.dirname(__file__), 'upstox_creds.json')
_memory_token: Optional[str] = None   # set via UI without file

def load_token() -> Optional[str]:
    """
    Load Upstox access token.
    Priority: upstox_token.json → upstox_creds.json → in-memory → None
    Prints clear message showing which source was used.
    """
    global _memory_token

    # 1. Try upstox_token.json (Analytics token or OAuth token)
    for fpath, label in [(TOKEN_FILE, 'upstox_token.json'), (CREDS_FILE, 'upstox_creds.json')]:
        if os.path.exists(fpath):
            try:
                with open(fpath) as f:
                    raw = f.read().strip()
                if not raw:
                    continue
                data = json.loads(raw)
                token = data.get('access_token', '').strip()
                if token and len(token) > 20:
                    print(f"[Token] Loaded from {label} ({token[:15]}...)")
                    return token
                else:
                    print(f"[Token] {label} exists but access_token is empty/short")
            except json.JSONDecodeError as e:
                print(f"[Token] {label} JSON error: {e}")
                print('[Token] File must be exactly: {"access_token": "your-token-here"}')
            except Exception as e:
                print(f"[Token] {label} read error: {e}")

    # 2. Try in-memory token (entered via UI)
    if _memory_token and len(_memory_token) > 20:
        print(f"[Token] Using in-memory token ({_memory_token[:15]}...)")
        return _memory_token

    print("[Token] No valid token found — will use Yahoo Finance fallback")
    return None

def set_memory_token(token: str) -> bool:
    """Set token from UI without requiring a file. Also saves to upstox_creds.json."""
    global _memory_token
    token = token.strip()
    if not token or len(token) < 20:
        return False
    _memory_token = token
    # Save to creds file so it persists across restarts
    try:
        with open(CREDS_FILE, 'w') as f:
            json.dump({'access_token': token, 'saved_at': datetime.now().isoformat()}, f, indent=2)
        print(f"[Token] Saved to {CREDS_FILE}")
    except Exception as e:
        print(f"[Token] Could not save to file: {e}")
    return True

def get_token_info() -> dict:
    """Return info about current token state for the UI."""
    global _memory_token

    # Check each source
    sources = []
    active_token = None
    active_source = None

    for fpath, label in [(TOKEN_FILE, 'upstox_token.json'), (CREDS_FILE, 'upstox_creds.json')]:
        if os.path.exists(fpath):
            try:
                data = json.loads(open(fpath).read().strip())
                tok = data.get('access_token','').strip()
                saved_at = data.get('saved_at', '')
                if tok and len(tok) > 20:
                    sources.append({'file': label, 'preview': tok[:20]+'...', 'saved_at': saved_at, 'valid': True})
                    if not active_token:
                        active_token = tok
                        active_source = label
                else:
                    sources.append({'file': label, 'valid': False, 'reason': 'Empty or too short'})
            except Exception as e:
                sources.append({'file': label, 'valid': False, 'reason': str(e)})

    if _memory_token and len(_memory_token) > 20:
        sources.append({'file': 'Browser UI', 'preview': _memory_token[:20]+'...', 'valid': True})
        if not active_token:
            active_token = _memory_token
            active_source = 'Browser UI'

    return {
        'has_token': active_token is not None,
        'active_source': active_source,
        'token_preview': active_token[:20]+'...' if active_token else None,
        'sources': sources,
    }

def _headers(token: str) -> dict:
    return {
        'Accept': 'application/json',
        'Authorization': f'Bearer {token}',
        'Api-Version': '2.0',
    }

def _get(url: str, token: str, timeout=15) -> dict:
    import urllib.request, ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers=_headers(token))
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
        return json.loads(r.read())

def exchange_code_for_token(api_key: str, api_secret: str, auth_code: str,
                             redirect_uri: str = "http://127.0.0.1:3000/") -> dict:
    """
    Exchange OAuth auth_code for access_token using API Key + Secret.
    Called when user does manual daily login with Algo Trading credentials.
    """
    import urllib.request, urllib.parse, ssl
    url = "https://api.upstox.com/v2/login/authorization/token"
    payload = urllib.parse.urlencode({
        "code":          auth_code,
        "client_id":     api_key,
        "client_secret": api_secret,
        "redirect_uri":  redirect_uri,
        "grant_type":    "authorization_code",
    }).encode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    ctx = ssl.create_default_context()
    ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, data=payload, headers=headers, method='POST')
    with urllib.request.urlopen(req, context=ctx, timeout=15) as r:
        return json.loads(r.read())

# Index instrument keys
INDEX_KEYS = {
    'NIFTY':     'NSE_INDEX|Nifty 50',
    'NIFTY50':   'NSE_INDEX|Nifty 50',
    'BANKNIFTY': 'NSE_INDEX|Nifty Bank',
    'FINNIFTY':  'NSE_INDEX|Nifty Fin Service',
}

def get_instrument_key(symbol: str) -> str:
    sym = symbol.upper().replace('.NS','').replace('-EQ','')
    if sym in INDEX_KEYS:
        return INDEX_KEYS[sym]
    return NIFTY100_KEYS.get(sym, NIFTY50_KEYS.get(sym, f'NSE_EQ|{sym}'))

# V3 interval mapping: unit + number
INTERVAL_MAP_V3 = {
    '1m':  ('minutes', '1'),
    '5m':  ('minutes', '5'),
    '15m': ('minutes', '15'),
    '30m': ('minutes', '30'),
    '1h':  ('hours',   '1'),
    '1d':  ('days',    '1'),
}

def _parse_candles(candles: list) -> pd.DataFrame:
    """Parse Upstox candle list → DataFrame."""
    df = pd.DataFrame(candles, columns=['ts','Open','High','Low','Close','Volume','OI'])
    df['ts'] = pd.to_datetime(df['ts'], utc=True).dt.tz_convert('Asia/Kolkata').dt.tz_localize(None)
    df = df.set_index('ts').sort_index()
    df = df[['Open','High','Low','Close','Volume']].apply(pd.to_numeric, errors='coerce').dropna()
    return df

def get_historical_candles(symbol: str, interval: str = '5m',
                            from_date: str = None, to_date: str = None) -> Tuple[pd.DataFrame, str]:
    """
    Fetch OHLCV candles using OFFICIAL upstox_client SDK.
    
    For minute-based intervals: uses V3 API (supports any minute interval)
    For day intervals: uses V2 API
    """
    token = load_token()
    if not token:
        print(f"[Upstox] No token — using Yahoo fallback for {symbol}")
        return _yahoo_fallback(symbol, interval, from_date, to_date), 'yahoo_fallback'

    try:
        import upstox_client
        from upstox_client.rest import ApiException
    except ImportError:
        print("[Upstox] upstox_client SDK not installed — Yahoo fallback")
        return _yahoo_fallback(symbol, interval, from_date, to_date), 'yahoo_fallback'

    instr = get_instrument_key(symbol)
    if from_date is None:
        to_dt = datetime.now()
        # 5m data limited to ~30 days, day candles can go back 1 year
        days_back = 5 if interval in ('5m','15m','1m') else 30
        fr_dt = to_dt - timedelta(days=days_back)
        from_date = fr_dt.strftime('%Y-%m-%d')
        to_date = to_dt.strftime('%Y-%m-%d')

    # Determine which API to use
    use_v3 = interval in ('1m','5m','15m','30m','1h')
    
    # V3 mapping: unit + interval-as-int
    v3_map = {
        '1m':  ('minutes', 1),
        '5m':  ('minutes', 5),
        '15m': ('minutes', 15),
        '30m': ('minutes', 30),
        '1h':  ('hours', 1),
    }
    # V2 mapping
    v2_map = {
        '1d': 'day', '1wk': 'week', '1mo': 'month',
    }

    config = upstox_client.Configuration()
    config.access_token = token
    api_client = upstox_client.ApiClient(config)

    all_candles = []

    try:
        if use_v3:
            unit, interval_num = v3_map[interval]
            history_api = upstox_client.HistoryV3Api(api_client)
            
            def _fetch_v3():
                return history_api.get_historical_candle_data1(
                    instrument_key=instr,
                    unit=unit,
                    interval=interval_num,
                    to_date=to_date,
                    from_date=from_date
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                response = ex.submit(_fetch_v3).result(timeout=20)
            
            if response and hasattr(response, 'data') and response.data:
                all_candles = response.data.candles or []
                if all_candles:
                    print(f"[Upstox V3 {interval}] {symbol}: {len(all_candles)} historical candles")
        else:
            # Day or larger — use V2
            v2_interval = v2_map.get(interval, 'day')
            history_api = upstox_client.HistoryApi(api_client)
            
            def _fetch_v2():
                return history_api.get_historical_candle_data1(
                    instrument_key=instr,
                    interval=v2_interval,
                    to_date=to_date,
                    from_date=from_date,
                    api_version='2.0'
                )
            
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                response = ex.submit(_fetch_v2).result(timeout=20)
            
            if response and hasattr(response, 'data') and response.data:
                all_candles = response.data.candles or []
                if all_candles:
                    print(f"[Upstox V2 {interval}] {symbol}: {len(all_candles)} historical candles")
        
        # Also try intraday for today's candles (V3)
        if use_v3:
            try:
                unit, interval_num = v3_map[interval]
                v3_api = upstox_client.HistoryV3Api(api_client)
                
                def _fetch_intra():
                    return v3_api.get_intra_day_candle_data(
                        instrument_key=instr,
                        unit=unit,
                        interval=interval_num
                    )
                
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    intra_response = ex.submit(_fetch_intra).result(timeout=15)
                
                if intra_response and hasattr(intra_response, 'data') and intra_response.data:
                    intra_candles = intra_response.data.candles or []
                    if intra_candles:
                        all_candles.extend(intra_candles)
                        print(f"[Upstox V3 intraday {interval}] {symbol}: +{len(intra_candles)} intraday candles")
            except Exception as e:
                # Intraday endpoint may not exist or be available
                pass
        
        if all_candles:
            df = _parse_candles(all_candles)
            # Remove duplicates (intraday may overlap historical)
            df = df[~df.index.duplicated(keep='last')]
            df = df.sort_index()
            print(f"[Upstox SDK] {symbol}: {len(df)} total candles ✓")
            return df, 'upstox_live'
        
        print(f"[Upstox SDK] {symbol}: empty response, falling back to Yahoo")
        return _yahoo_fallback(symbol, interval, from_date, to_date), 'yahoo_fallback'

    except ApiException as e:
        code = e.status if hasattr(e, 'status') else ''
        print(f"[Upstox SDK] {symbol}: ApiException {code}: {str(e)[:150]}")
        return _yahoo_fallback(symbol, interval, from_date, to_date), 'yahoo_fallback'
    except Exception as e:
        print(f"[Upstox SDK] {symbol}: {type(e).__name__}: {e}")
        return _yahoo_fallback(symbol, interval, from_date, to_date), 'yahoo_fallback' 

def get_live_quote(symbol: str) -> dict:
    """Get current live price from Upstox."""
    token = load_token()
    if not token:
        return {}
    instr = get_instrument_key(symbol)
    instr_enc = instr.replace('|','%7C')
    url = f"https://api.upstox.com/v2/market-quote/ohlc?instrument_key={instr_enc}&interval=I1"
    try:
        data = _get(url, token, timeout=8)
        d = data.get('data', {})
        key = list(d.keys())[0] if d else None
        if key:
            q = d[key]
            ohlc = q.get('ohlc', {})
            return {
                'price':  q.get('last_price', 0),
                'open':   ohlc.get('open', 0),
                'high':   ohlc.get('high', 0),
                'low':    ohlc.get('low', 0),
                'close':  ohlc.get('close', 0),
                'volume': q.get('volume', 0),
                'change': q.get('net_change', 0),
                'change_pct': q.get('net_change', 0) / ohlc.get('close', 1) * 100 if ohlc.get('close') else 0,
            }
    except Exception as e:
        print(f"[Upstox Quote] {symbol}: {e}")
    return {}


def get_batch_quotes(symbols: list) -> dict:
    """Get live quotes for multiple symbols in one call."""
    token = load_token()
    if not token:
        return {}
    # Upstox allows comma-separated instrument keys (max 500)
    keys = [get_instrument_key(s) for s in symbols[:50]]
    encoded = ','.join(k.replace('|','%7C') for k in keys)
    url = f"https://api.upstox.com/v2/market-quote/quotes?instrument_key={encoded}"
    try:
        data = _get(url, token, timeout=15)
        result = {}
        for sym, key in zip(symbols, keys):
            canon_key = key.replace('%7C','|')
            # Upstox returns data keyed by instrument key
            q = data.get('data', {}).get(canon_key, {})
            if q:
                d = q.get('depth', {})
                ohlc = q.get('ohlc', {})
                result[sym] = {
                    'price':      q.get('last_price', 0),
                    'change':     q.get('net_change', 0),
                    'change_pct': q.get('net_change', 0)/ohlc.get('close',1)*100 if ohlc.get('close') else 0,
                    'volume':     q.get('volume', 0),
                    'high':       ohlc.get('high', 0),
                    'low':        ohlc.get('low', 0),
                }
        return result
    except Exception as e:
        print(f"[Upstox Batch] Error: {e}")
        return {}


def check_token() -> dict:
    """Verify token using official Upstox SDK."""
    token = load_token()
    if not token:
        return {
            'has_token': False,
            'status': 'No token found. Paste your token in the Setup tab.',
            'token_preview': None,
            'active_broker': 'none'
        }

    try:
        import upstox_client
        from upstox_client.rest import ApiException
    except ImportError:
        return {
            'has_token': True,
            'status': '⚠️ upstox_client SDK not installed. Run: pip install upstox-python-sdk',
            'token_preview': token[:20] + '...',
            'active_broker': 'none'
        }

    try:
        config = upstox_client.Configuration()
        config.access_token = token
        api_client = upstox_client.ApiClient(config)
        history_api = upstox_client.HistoryApi(api_client)

        today = datetime.now().strftime('%Y-%m-%d')
        weekago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')

        def _test():
            return history_api.get_historical_candle_data1(
                instrument_key='NSE_EQ|INE002A01018',
                interval='day',
                to_date=today,
                from_date=weekago,
                api_version='2.0'
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            response = ex.submit(_test).result(timeout=12)

        if response and hasattr(response, 'data') and response.data:
            candles = response.data.candles or []
            if candles:
                latest = candles[0]
                return {
                    'has_token': True,
                    'status': f'✅ Upstox SDK WORKING! Got {len(candles)} RELIANCE day candles. Latest: ₹{latest[4]} ({latest[0][:10]})',
                    'token_preview': token[:20] + '...',
                    'active_broker': 'upstox'
                }

        return {
            'has_token': True,
            'status': '⚠️ Token accepted but no candles returned. Market may be closed.',
            'token_preview': token[:20] + '...',
            'active_broker': 'upstox_limited'
        }

    except ApiException as e:
        code = e.status if hasattr(e, 'status') else ''
        if code == 401:
            msg = '❌ Token invalid (401). Run test_upstox_official.py to generate a fresh one.'
        elif code == 403:
            msg = '❌ Token forbidden (403). API scope not enabled — try regenerating token.'
        else:
            msg = f'⚠️ API error {code}: {str(e)[:100]}'
        return {
            'has_token': True,
            'status': msg,
            'token_preview': token[:20] + '...',
            'active_broker': 'none'
        }
    except Exception as e:
        return {
            'has_token': True,
            'status': f'⚠️ Error: {type(e).__name__}: {str(e)[:100]}',
            'token_preview': token[:20] + '...',
            'active_broker': 'none'
        }

# ── Yahoo Finance fallback ──────────────────────────────────────
DEMO_PRICES = {
    'RELIANCE':1365,'TCS':3800,'HDFCBANK':1890,'INFY':1560,'ICICIBANK':1340,
    'HINDUNILVR':2380,'SBIN':790,'BAJFINANCE':7600,'KOTAKBANK':2050,'ITC':440,
    'LT':3650,'AXISBANK':1220,'ASIANPAINT':2700,'MARUTI':12500,'TITAN':3400,
    'SUNPHARMA':1720,'TATAMOTORS':720,'WIPRO':480,'ULTRACEMCO':11000,'BAJAJFINSV':1820,
    'NTPC':355,'POWERGRID':310,'ONGC':265,'TATASTEEL':155,'ADANIPORTS':1250,
    'TECHM':1480,'HCLTECH':1650,'NESTLEIND':24000,'CIPLA':1530,'DRREDDY':6200,
}

def _yahoo_fallback(symbol: str, interval: str = '5m',
                    from_date: str = None, to_date: str = None) -> pd.DataFrame:
    """Try Yahoo Finance, then demo data."""
    try:
        import yfinance as yf
        ticker = symbol.upper()
        if not ticker.endswith('.NS'): ticker += '.NS'
        tk = yf.Ticker(ticker)
        if from_date and to_date:
            end_dt = (datetime.strptime(to_date,'%Y-%m-%d')+timedelta(days=1)).strftime('%Y-%m-%d')
            df = tk.history(start=from_date, end=end_dt, interval=interval, auto_adjust=True, timeout=10)
        else:
            df = tk.history(period='5d', interval=interval, auto_adjust=True, timeout=10)
        if df is not None and not df.empty:
            df.index = df.index.tz_localize(None) if df.index.tzinfo else df.index
            return df[['Open','High','Low','Close','Volume']].dropna()
    except:
        pass
    # Demo data
    return _make_demo(symbol, 110, from_date)

def _make_demo(symbol: str, n: int = 110, date_str: str = None) -> pd.DataFrame:
    """Generate realistic demo candles. Always uses fixed past dates to avoid time-filter issues."""
    np.random.seed(abs(hash(symbol)) % 9999)
    base = float(DEMO_PRICES.get(symbol.upper().replace('.NS',''), 1000))
    price = base * (1 + np.random.uniform(-0.02, 0.02))
    # Use a fixed reference date so we always get full trading day candles
    if date_str:
        try: ref = datetime.strptime(date_str,'%Y-%m-%d')
        except: ref = datetime(2025, 5, 15)
    else:
        # Always use last known trading day reference so time filter never strips candles
        ref = datetime(2025, 5, 15)   # Friday May 15 2025 — safe reference
    
    rows = []
    day_offset = 0
    generated = 0
    while generated < n and day_offset < 10:
        day = ref - timedelta(days=day_offset)
        if day.weekday() >= 5:  # skip weekends
            day_offset += 1
            continue
        # Generate full trading day: 9:15 to 15:30 = 75 candles of 5m
        trading_start = day.replace(hour=9, minute=15, second=0, microsecond=0)
        for slot in range(75):
            if generated >= n: break
            ts = trading_start + timedelta(minutes=5*slot)
            o = price
            price = price*(1+np.random.normal(0.0002,0.003))
            c = price
            rng = abs(price)*np.random.uniform(0.001,0.006)
            rows.append({'Open':round(o,2),'High':round(max(o,c)+rng*0.4,2),
                         'Low':round(min(o,c)-rng*0.4,2),'Close':round(c,2),
                         'Volume':int(np.random.uniform(150000,900000)),'ts':ts})
            generated += 1
        day_offset += 1
    if not rows: return pd.DataFrame()
    df = pd.DataFrame(rows).set_index('ts').sort_index()
    df.index.name = None
    return df[['Open','High','Low','Close','Volume']]
