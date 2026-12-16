#!/bin/bash
# 싸비사촌 맥 버전 실행 (처음 한 번은 필요한 부품을 자동으로 받아서 1~3분 걸려요)
cd "$(dirname "$0")"
DATA="$HOME/Library/Application Support/SSABI_SACHON"
VENV="$DATA/venv"
mkdir -p "$DATA"

# python.org 파이썬을 먼저 씀 (화면 라이브러리가 제대로 들어 있음)
PY=""
for p in /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if [ -x "$p" ] && "$p" -c "import tkinter; tkinter.Tk().destroy()" >/dev/null 2>&1; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then
  echo "파이썬이 없어요. 열리는 페이지에서 「Download Python」을 눌러 설치한 뒤 START.command를 다시 실행하세요."
  open "https://www.python.org/downloads/macos/"
  read -n 1 -s -r -p "아무 키나 누르면 닫혀요"; exit 1
fi

if [ ! -x "$VENV/bin/python" ] || [ requirements-mac.txt -nt "$VENV/.ok" ]; then
  echo "[싸비사촌] 처음 준비 중이에요 (1~3분)…"
  rm -rf "$VENV"
  "$PY" -m venv "$VENV" || { echo "준비 실패"; read -n 1 -s; exit 1; }
  "$VENV/bin/python" -m pip install -q --upgrade pip
  "$VENV/bin/python" -m pip install -q -r requirements-mac.txt || { echo "부품 설치 실패 · 인터넷 연결을 확인하세요"; read -n 1 -s; exit 1; }
  touch "$VENV/.ok"
fi
echo "[싸비사촌] 실행 중 · 이 창은 닫아도 돼요"
nohup "$VENV/bin/python" app/sachon.py >"$DATA/run.log" 2>&1 &
sleep 2
osascript -e 'tell application "Terminal" to close (every window whose name contains "START.command")' >/dev/null 2>&1 &
exit 0
