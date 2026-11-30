@echo off
chcp 65001 >nul
cd /d "%~dp0"
title COB 브릿지 설치 및 시작

rem ---- 파이썬 찾기 (pythonw = 창 없이 도는 파이썬) ----
set "PYW="
for /f "delims=" %%p in ('python -c "import sys,os;print(os.path.dirname(sys.executable))" 2^>nul') do set "PYW=%%p\pythonw.exe"
if not defined PYW goto nopython
if not exist "%PYW%" goto nopython

rem ---- 필요한 패키지 없으면 설치 (보드: pyserial, 서버: requests grpcio google-cloud-firestore) ----
python -c "import serial, requests, grpc, google.cloud.firestore_v1" 2>nul || (
  echo 필요한 파이썬 패키지 설치 중...
  python -m pip install -r "%~dp0pc\requirements.txt" || goto fail
)

rem ---- 윈도우 로그인 때 자동실행 등록 (현재 사용자) ----
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v COB_Bridge /t REG_SZ /d "\"%PYW%\" \"%~dp0pc\bridge.py\" --auto" /f >nul || goto fail
echo 자동실행 등록 완료: 다음 로그인부터 브릿지가 저절로 켜집니다.

rem ---- 디스플레이 고르고 브릿지 시작 ----
start "" "%PYW%" "%~dp0pc\bridge.py"
echo 디스플레이 선택 창, 이어서 서버 로그인 창이 뜹니다. 이 창은 3초 뒤 닫힙니다.
timeout /t 3 >nul
exit /b 0

:nopython
echo 파이썬을 찾지 못했습니다. https://www.python.org 에서 설치할 때 "Add python.exe to PATH" 를 체크해 주세요.
pause
exit /b 1

:fail
echo 실패했습니다. 위 메시지를 확인해 주세요.
pause
exit /b 1
