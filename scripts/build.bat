@echo off
rem Build FlowSync single-file executable: dist\FlowSync.exe
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
pushd "%ROOT%"
py -3.12 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name FlowSync ^
  --icon "%ROOT%\assets\icon.ico" ^
  --version-file "%ROOT%\scripts\version_info.txt" ^
  --add-data "%ROOT%\assets;assets" ^
  --collect-submodules watchdog ^
  --distpath "%ROOT%\dist" --workpath "%ROOT%\build\work" --specpath "%ROOT%\build" ^
  app.py
if errorlevel 1 (
  echo [FlowSync] Build failed
  popd
  exit /b 1
)
echo [FlowSync] Build OK: %ROOT%\dist\FlowSync.exe
popd
endlocal
