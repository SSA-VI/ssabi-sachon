@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [싸비사촌] 설치를 시작해요 (처음 한 번만)
python -c "import sys" >nul 2>nul
if errorlevel 1 (
  echo 파이썬이 없어서 설치해요...
  winget install -e --id Python.Python.3.13 --scope user
  echo.
  echo 파이썬 설치가 끝났어요. 이 창을 닫고 INSTALL.bat 을 한 번 더 실행하세요.
  pause
  exit /b
)
python -m pip install --user -r requirements.txt
if errorlevel 1 (
  echo 설치 중 오류가 났어요. 위 내용을 캡처해서 알려주세요.
  pause
  exit /b
)
echo.
echo 설치 완료! 이제 START.bat 을 실행하세요.
pause