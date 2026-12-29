@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHASHSEED=1"
set "SOURCE_DATE_EPOCH="
for /f %%i in ('git log -1 --format^=%%ct') do set "SOURCE_DATE_EPOCH=%%i"
if not defined SOURCE_DATE_EPOCH exit /b 1
python -I -c "import sys; assert sys.version_info[:3] == (3,14,11) and sys.maxsize > 2**32, 'Requires Python 3.14.11 x64'" || exit /b 1
set "work=%TEMP%\FidelityBuild-%RANDOM%-%RANDOM%"
if defined GITHUB_ACTIONS set "work=%RUNNER_TEMP%\FidelityBuild"
mkdir "%work%" || exit /b 1
set "PYINSTALLER_CONFIG_DIR=%work%\cache"
python -I -m venv "%work%\venv" || exit /b 1
set "py=%work%\venv\Scripts\python.exe"
"%py%" -m pip --isolated install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-build.txt || exit /b 1
"%py%" -m pip check || exit /b 1
"%py%" -m pip freeze --all
"%py%" -m unittest -v || exit /b 1
"%py%" -m PyInstaller --onefile --windowed --clean --noconfirm --name FidelityToQFX --distpath dist --workpath "%work%\converter" --specpath "%work%" fidelity_to_qfx.py || exit /b 1
"%py%" -m PyInstaller --onefile --windowed --clean --noconfirm --name YNABReconcile --distpath dist --workpath "%work%\reconcile" --specpath "%work%" reconcile_ynab.py || exit /b 1
