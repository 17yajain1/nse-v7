"""
test_upstox_official.py
─────────────────────────────────────────────────────────
Tests the EXACT same flow as the working YouTube tutorial.
Uses official upstox_client SDK to rule out any code issues.

Steps:
  1. Generates login URL
  2. You log in, copy the code from redirect URL
  3. Paste code → exchanges for token
  4. Tests if token works for fetching candles

Run: python test_upstox_official.py
"""
import upstox_client
from upstox_client.rest import ApiException
import webbrowser
from datetime import datetime, timedelta

# ─────────────────────────────────────────────
# FILL THESE IN — same as your Upstox Algo Trading app
# ─────────────────────────────────────────────
CLIENT_ID     = "46e30355-7583-4ff8-8279-44fb674c9736"   # your API Key
CLIENT_SECRET = "PASTE_YOUR_SECRET_HERE"                   # your API Secret
REDIRECT_URI  = "http://127.0.0.1:3000/"                   # MUST match Upstox app exactly
# ─────────────────────────────────────────────

print("="*60)
print("  UPSTOX OFFICIAL SDK TEST")
print("="*60)

# Step 1: Build login URL
login_url = (
    f"https://api.upstox.com/v2/login/authorization/dialog"
    f"?response_type=code"
    f"&client_id={CLIENT_ID}"
    f"&redirect_uri={REDIRECT_URI}"
)
print(f"\nStep 1: Opening login URL in browser...")
print(f"URL: {login_url}\n")
webbrowser.open(login_url)

# Step 2: Get auth code from user
print("After logging in, you'll see a 'site can't be reached' page.")
print("Look at the URL bar — it will show:")
print(f"  {REDIRECT_URI}?code=XXXXXX\n")
auth_code = input("Paste ONLY the code value (after code=): ").strip()
if auth_code.startswith("code="):
    auth_code = auth_code[5:]
print(f"\nUsing code: {auth_code}\n")

# Step 3: Exchange code for token using OFFICIAL SDK
print("Step 2: Exchanging code for access token (using official SDK)...")
try:
    api_instance = upstox_client.LoginApi()
    response = api_instance.token(
        api_version='2.0',
        code=auth_code,
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        redirect_uri=REDIRECT_URI,
        grant_type='authorization_code'
    )
    print(f"\n✅ SUCCESS!")
    print(f"Response: {response}\n")
    
    access_token = response.access_token
    print(f"Access Token: {access_token[:30]}...")
    
    # Save token
    import json
    with open('upstox_token.json', 'w') as f:
        json.dump({'access_token': access_token}, f, indent=2)
    print(f"✅ Saved to upstox_token.json")
    
    # Step 4: Test fetching candles
    print("\nStep 3: Testing historical candle fetch...")
    config = upstox_client.Configuration()
    config.access_token = access_token
    
    history_api = upstox_client.HistoryApi(upstox_client.ApiClient(config))
    today = datetime.now().strftime('%Y-%m-%d')
    weekago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')
    
    candles = history_api.get_historical_candle_data1(
        instrument_key='NSE_EQ|INE002A01018',  # RELIANCE
        interval='day',
        to_date=today,
        from_date=weekago,
        api_version='2.0'
    )
    print(f"✅ Got {len(candles.data.candles)} candles for RELIANCE!")
    print(f"Latest: {candles.data.candles[0] if candles.data.candles else 'none'}")
    print(f"\n{'='*60}")
    print(f"  ✅ EVERYTHING WORKS! Live data confirmed.")
    print(f"  Your app will now use live Upstox data.")
    print(f"{'='*60}")
    
except ApiException as e:
    print(f"\n❌ ApiException: {e}")
    print(f"\nThis means the credentials or redirect URI doesn't match.")
    print(f"Check on developer.upstox.com that Redirect URL is EXACTLY:")
    print(f"  {REDIRECT_URI}")
except Exception as e:
    print(f"\n❌ Error: {e}")
