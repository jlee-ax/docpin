@echo off
setlocal DisableDelayedExpansion
title DocPin Setup
echo Preparing DocPin. Keep this window open until DocPin opens or Windows asks you to restart.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -ExecutionPolicy RemoteSigned -File "%~dp0docpin.ps1" -Action setup -InteractiveSetup
set "DocPinResult=%ERRORLEVEL%"
if not "%DocPinResult%"=="0" pause
exit /b %DocPinResult%
