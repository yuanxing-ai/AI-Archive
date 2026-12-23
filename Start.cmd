@echo off
setlocal
pushd "%~dp0"
if not exist "edition.txt" goto unpack
if not exist "queue_store.py" goto unpack
if not exist "version.py" goto unpack
if not exist "software_update.py" goto unpack
if not exist "catalog_ui.py" goto unpack
if not exist "catalog_store.py" goto unpack
if not exist "public_catalog.py" goto unpack
if not exist "update_ui.py" goto unpack
if not exist "direct101.py" goto unpack
if not exist "model_updates.py" goto unpack
if not exist "catalog.json" goto unpack
if not exist "community.py" goto unpack
if not exist "vault9.py" goto unpack
if not exist "providers9.py" goto unpack
if not exist "offline_ui.py" goto unpack
if not exist "restore9.py" goto unpack
if not exist "rescue9.py" goto unpack
if not exist "demo9.py" goto unpack
if not exist "cleanup92.py" goto unpack
if not exist "tasks91.py" goto unpack
if not exist "sources91.py" goto unpack
if not exist "shelf.py" goto unpack
if not exist "layout.py" goto unpack
if not exist "engine.py" goto unpack
if not exist "queue95.py" goto unpack
if not exist "talk94.py" goto unpack
if not exist "track93.py" goto unpack
if not exist "watch.py" goto unpack
if not exist "watch_ui.py" goto unpack
if not exist "local_schedule.py" goto unpack
if not exist "retention.py" goto unpack
if not exist "maintenance.py" goto unpack
if not exist "assistant_ui.py" goto unpack
if not exist "codex_bridge.py" goto unpack
if not exist "tips100.py" goto unpack
if not exist "views96.py" goto unpack
if not exist "dashboard.py" goto unpack
if not exist "inventory.py" goto unpack
if not exist "monitor.py" goto unpack
py -3 -c "import tkinter,sys; assert sys.version_info >= (3,9)" >nul 2>&1
if not errorlevel 1 (
  py -3 -B start.py
  goto finish
)
python -c "import tkinter,sys; assert sys.version_info >= (3,9)" >nul 2>&1
if not errorlevel 1 (
  python -B start.py
  goto finish
)
echo Please install Python 3 with Tcl/Tk from https://www.python.org/downloads/windows/
echo Then reopen Start.cmd. No external packages required.
pause
goto exit
:unpack
echo Please extract the entire ZIP file before starting.
pause
goto exit
:finish
if errorlevel 1 pause
:exit
popd
endlocal
