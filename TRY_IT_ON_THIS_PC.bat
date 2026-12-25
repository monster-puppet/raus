@echo off
cd /d "%~dp0"
start "" /min cmd /c "timeout /t 3 >nul & start http://localhost:8642"
echo Pretend machine. Close this window to stop.
python -c "import aiohttp, cryptography, cv2, numpy" || (echo Missing parts. Run: python -m pip install numpy opencv-python aiohttp cryptography & pause & exit /b)
python launch.py virtual
pause
