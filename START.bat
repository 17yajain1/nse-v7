@echo off
title NSE Signal Engine v2
color 0A
echo.
echo  ================================================
echo   NSE INTRADAY SIGNAL ENGINE v2
echo   Upstox Live Data + Expert Pattern Strategy
echo  ================================================
echo.
echo  Installing dependencies...
pip install -r requirements.txt -q
echo.
echo  IMPORTANT: Run upstox_token.py FIRST every morning!
echo  Step 1: python upstox_token.py  (get fresh token)
echo  Step 2: python app.py           (start engine)
echo.
echo  Starting engine...
echo  Open browser at: http://localhost:5000
echo.
python app.py
pause
