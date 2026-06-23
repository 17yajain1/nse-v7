"""
Run this script to find out exactly what Upstox is doing with your token.
Usage:  python test_token.py
"""
import json, urllib.request, ssl
from datetime import datetime, timedelta

# Load token
with open('upstox_token.json') as f:
    token = json.load(f)['access_token'].strip()
print(f"Token loaded: {token[:25]}...")
print(f"Token length: {len(token)} chars\n")

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

def test(name, url, method='GET', data=None):
    print(f"\n--- {name} ---")
    print(f"URL: {url[:90]}...")
    try:
        req = urllib.request.Request(url, method=method, headers={
            'Accept': 'application/json',
            'Authorization': f'Bearer {token}',
            'Api-Version': '2.0',
        })
        with urllib.request.urlopen(req, context=ctx, timeout=10) as r:
            body = json.loads(r.read())
            print(f"✅ HTTP {r.status}")
            print(f"Response: {json.dumps(body)[:300]}")
            return True
    except urllib.error.HTTPError as e:
        err_body = e.read().decode()
        print(f"❌ HTTP {e.code}")
        print(f"Response: {err_body[:300]}")
        return False
    except Exception as e:
        print(f"❌ Error: {e}")
        return False

# Test 1: User profile - works with any valid token
test("Test 1: User Profile", "https://api.upstox.com/v2/user/profile")

# Test 2: V2 historical candle - day (works with both Analytics + Algo)
today = datetime.now().strftime('%Y-%m-%d')
weekago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')
test("Test 2: V2 Day Candles", 
     f"https://api.upstox.com/v2/historical-candle/NSE_EQ%7CINE002A01018/day/{today}/{weekago}")

# Test 3: V2 30-minute candle
test("Test 3: V2 30min Candles",
     f"https://api.upstox.com/v2/historical-candle/NSE_EQ%7CINE002A01018/30minute/{today}/{weekago}")

# Test 4: V3 candle (newer API)
test("Test 4: V3 5min Candles",
     f"https://api.upstox.com/v3/historical-candle/NSE_EQ%7CINE002A01018/minutes/5/{today}/{weekago}")

# Test 5: Market quote (LTP)
test("Test 5: Live LTP Quote",
     "https://api.upstox.com/v2/market-quote/ltp?instrument_key=NSE_EQ%7CINE002A01018")

print("\n" + "="*50)
print("Tell me which tests show ✅ and which show ❌")
print("="*50)
