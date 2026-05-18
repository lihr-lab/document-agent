@echo off
setlocal
cd /d "%~dp0"
set DOC_AGENT_DEBUG=0

if exist "D:\anaconda\envs\document-agent\python.exe" (
  "D:\anaconda\envs\document-agent\python.exe" api_server.py
) else if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" api_server.py
) else (
  python api_server.py
)
