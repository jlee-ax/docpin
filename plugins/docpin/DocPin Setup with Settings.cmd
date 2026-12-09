@echo off
setlocal DisableDelayedExpansion
title DocPin Setup
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -ExecutionPolicy RemoteSigned -File "%~dp0docpin.ps1" -Action setup -SelectSetupSettings
set "DocPinResult=%ERRORLEVEL%"
if not "%DocPinResult%"=="0" pause
exit /b %DocPinResult%
