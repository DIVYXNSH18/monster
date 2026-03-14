@echo off
echo ===================================
echo Monster - Full Stack Launcher
echo ===================================

REM Kill any existing processes on ports 8001 and 5173
echo.
echo [1/5] Cleaning up existing processes...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :8001 ^| findstr LISTENING') do taskkill /PID %%a /F >nul 2>&1
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :5173 ^| findstr LISTENING') do taskkill /PID %%a /F >nul 2>&1
timeout /t 1 /nobreak >nul

REM Check backend .env
echo.
echo [2/5] Checking Configuration...
if not exist "backend\.env" (
    echo Error: backend\.env not found
    pause
    exit /b 1
)

REM Ensure frontend .env has correct port
echo VITE_API_URL=http://localhost:8001 > "frontend\.env"

REM Setup venv if needed
echo.
echo [3/5] Setting up Python environment...
if not exist "backend\venv2" (
    py -3.11 -m venv backend\venv2
)

REM Install backend dependencies if needed
backend\venv2\Scripts\python.exe -c "import uvicorn" >nul 2>&1
if errorlevel 1 (
    echo Installing backend dependencies...
    backend\venv2\Scripts\python.exe -m pip install fastapi "uvicorn[standard]" python-dotenv "python-jose[cryptography]" httpx pydantic langgraph langchain langchain-groq langchain-community google-generativeai gitpython PyGithub "passlib[bcrypt]" python-multipart aiofiles redis docker -q
)

REM Install frontend dependencies if needed
echo.
echo [4/5] Checking frontend dependencies...
if not exist "frontend\node_modules" (
    echo Installing frontend dependencies...
    cd frontend
    call npm install --silent
    cd ..
)

REM Start backend
echo.
echo [5/5] Starting servers...
start "Monster Backend" cmd /k "cd /d %~dp0backend && venv2\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8001"

REM Wait for backend to be ready
timeout /t 4 /nobreak >nul

REM Start frontend
start "Monster Frontend" cmd /k "cd /d %~dp0frontend && npm run dev"

echo.
echo ===================================
echo Monster is running!
echo ===================================
echo.
echo Frontend: http://localhost:5173
echo Backend:  http://localhost:8001
echo API Docs: http://localhost:8001/docs
echo.
echo Press any key to stop all services...
pause >nul

REM Cleanup
taskkill /FI "WindowTitle eq Monster Backend*" /T /F >nul 2>&1
taskkill /FI "WindowTitle eq Monster Frontend*" /T /F >nul 2>&1
echo Services stopped.
