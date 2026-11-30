@echo off
chcp 65001 >nul
title COB 브릿지 자동실행 삭제
reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v COB_Bridge >nul 2>nul
if errorlevel 1 (
  echo 자동실행에 등록되어 있지 않습니다.
) else (
  reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v COB_Bridge /f >nul
  echo 자동실행에서 삭제했습니다. 다음 로그인부터 브릿지가 켜지지 않습니다.
)
echo 지금 켜져 있는 브릿지는 창을 닫으면 꺼집니다.
pause
