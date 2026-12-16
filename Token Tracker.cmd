@echo off
cd /d "%~dp0"
python -c "import urllib.request,webbrowser; url='http://127.0.0.1:8765/'; page=urllib.request.urlopen(url,timeout=2).read(); assert b'<title>Token Tracker</title>' in page; webbrowser.open(url)" 2>nul
if not errorlevel 1 exit /b 0
python app.py --open
if errorlevel 1 pause
