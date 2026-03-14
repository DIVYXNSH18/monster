#!/bin/bash

echo "==================================="
echo "PipelineIQ - Full Stack Launcher"
echo "==================================="

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "\n${YELLOW}[1/5] Checking Backend Configuration...${NC}"
if [ ! -f "backend/.env" ]; then
    echo -e "${RED}Error: backend/.env not found${NC}"
    echo "Creating from .env.example..."
    cp backend/.env.example backend/.env
    echo -e "${YELLOW}Please edit backend/.env with your API keys${NC}"
    exit 1
fi

echo -e "\n${YELLOW}[2/5] Checking Frontend Configuration...${NC}"
if [ ! -f "frontend/.env" ]; then
    echo "Creating frontend/.env..."
    echo "VITE_API_URL=http://localhost:8001" > frontend/.env
fi

echo -e "\n${YELLOW}[3/5] Installing Backend Dependencies...${NC}"
cd backend
if [ ! -d "venv2" ]; then
    python3 -m venv venv2
fi
source venv2/bin/activate
pip install -r requirements.txt -q
cd ..

echo -e "\n${YELLOW}[4/5] Installing Frontend Dependencies...${NC}"
cd frontend
npm install --silent
cd ..

echo -e "\n${YELLOW}[5/5] Starting Servers...${NC}"
cd backend
source venv2/bin/activate
uvicorn main:app --host 0.0.0.0 --port 8001 &
BACKEND_PID=$!
cd ..

sleep 4

cd frontend
npm run dev &
FRONTEND_PID=$!
cd ..

echo -e "\n${GREEN}==================================="
echo "Services Started!"
echo "===================================${NC}"
echo ""
echo "Frontend: http://localhost:5173"
echo "Backend:  http://localhost:8001"
echo "API Docs: http://localhost:8001/docs"
echo ""
echo "Press Ctrl+C to stop"

cleanup() {
    echo -e "\n${YELLOW}Stopping services...${NC}"
    kill $BACKEND_PID 2>/dev/null
    kill $FRONTEND_PID 2>/dev/null
    echo -e "${GREEN}Done${NC}"
    exit 0
}

trap cleanup INT TERM
wait
