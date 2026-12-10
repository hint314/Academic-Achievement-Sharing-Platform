@echo off
setlocal
pushd "%~dp0..\backend"
if errorlevel 1 exit /b 1
"..\.venv\Scripts\python.exe" -m app.cli create-admin %*
set "aasp_exit_code=%errorlevel%"
popd
exit /b %aasp_exit_code%
