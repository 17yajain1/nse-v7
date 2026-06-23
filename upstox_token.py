"""
Upstox Daily Token Generator
------------------------------
Run this script every morning before trading.
It will:
  1. Open the Upstox login page in your browser
  2. Start a local server to catch the redirect
  3. Automatically extract the `code`
  4. Exchange it for an access_token
  5. Save the token to `upstox_token.json`

Usage:
    python upstox_token.py

Then in your other scripts:
    import json
    token = json.load(open("upstox_token.json"))["access_token"]
"""

import json
import webbrowser
import requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

# ─────────────────────────────────────────────
# CONFIGURE THESE ONCE (never change after setup)
# ─────────────────────────────────────────────
CLIENT_ID     = "46e30355-7583-4ff8-8279-44fb674c9736"       # API Key from Upstox Developer Portal
CLIENT_SECRET = "oob8fghjp1"   # Secret Key from Upstox Developer Portal
REDIRECT_URI  = "http://127.0.0.1:3000/"  # Must match exactly what you set in the app
PORT          = 3000
TOKEN_FILE    = "upstox_token.json"
# ─────────────────────────────────────────────

auth_code = None  # will be captured by the local server


class CallbackHandler(BaseHTTPRequestHandler):
    """Handles the redirect from Upstox after login."""

    def do_GET(self):
        global auth_code

        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if "code" in params:
            auth_code = params["code"][0]

            # Send a nice success page to the browser
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(b"""
                <html><body style="font-family:sans-serif;text-align:center;padding:60px;background:#0f172a;color:#22d3ee">
                <h1>&#10003; Login Successful!</h1>
                <p style="color:#94a3b8">Access token has been saved. You can close this tab.</p>
                </body></html>
            """)
        else:
            # Something went wrong
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Error: no code found in redirect.")

        # Shut down server after handling one request
        self.server.shutdown_flag = True

    def log_message(self, format, *args):
        pass  # suppress server logs


class ShutdownableServer(HTTPServer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.shutdown_flag = False

    def serve_until_code(self):
        while not self.shutdown_flag:
            self.handle_request()


def get_auth_code():
    """Open browser and wait for Upstox to redirect with auth code."""
    login_url = (
        f"https://api.upstox.com/v2/login/authorization/dialog"
        f"?client_id={CLIENT_ID}"
        f"&redirect_uri={REDIRECT_URI}"
        f"&response_type=code"
    )

    print("Opening Upstox login in your browser...")
    print(f"URL: {login_url}\n")
    webbrowser.open(login_url)

    print(f"Waiting for login (local server on port {PORT})...")
    server = ShutdownableServer(("127.0.0.1", PORT), CallbackHandler)
    server.serve_until_code()

    return auth_code


def exchange_code_for_token(code):
    """Exchange the auth code for an access token."""
    response = requests.post(
        "https://api.upstox.com/v2/login/authorization/token",
        headers={
            "accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "code": code,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        },
    )

    if response.status_code != 200:
        print(f"ERROR: Token exchange failed ({response.status_code})")
        print(response.text)
        return None

    return response.json()


def main():
    print("=" * 50)
    print("   Upstox Daily Token Generator")
    print("=" * 50)

    # Step 1: Get auth code via browser
    code = get_auth_code()
    if not code:
        print("ERROR: Failed to capture auth code.")
        return

    print(f"Auth code captured: {code[:10]}...")

    # Step 2: Exchange for access token
    print("Exchanging code for access token...")
    token_data = exchange_code_for_token(code)
    if not token_data:
        return

    # Step 3: Save to file
    with open(TOKEN_FILE, "w") as f:
        json.dump(token_data, f, indent=2)

    print(f"\n✓ Access token saved to: {TOKEN_FILE}")
    print(f"✓ Token preview: {token_data['access_token'][:30]}...")
    print("\nYou can now run your trading/streaming scripts!")


if __name__ == "__main__":
    main()
