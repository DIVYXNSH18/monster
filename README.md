# PipelineIQ — Monster CI/CD AI Agent

**Team Jigyasa · RIFT 2026**

## Overview

Autonomous DevOps agent that detects, analyzes, and fixes CI/CD pipeline failures using a multi-agent AI architecture built with LangGraph and Groq (Llama 3.3 70B).

## Architecture

```
React Dashboard → FastAPI (port 8001) → LangGraph Orchestrator
                                               │
              ┌────────────────────────────────┤
              ▼                                ▼
        Clone Repo                      Detect Failures
              │                                │
              ▼                                ▼
        Analyze Failures              Generate Fixes (Groq)
              │                                │
              ▼                                ▼
         Apply Fixes                      Run Tests
              │                                │
              └────────────────────────────────┘
                                │
                          Commit Changes
```

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 19, Vite |
| Backend | FastAPI, Python 3.11 |
| AI | LangGraph, LangChain, Groq (Llama 3.3 70B) |
| Auth | GitHub OAuth, JWT |
| Execution | subprocess (Docker optional) |

## Setup

### Prerequisites
- Python 3.11+
- Node.js 18+
- [Groq API key](https://console.groq.com) (free tier)
- GitHub OAuth App

### 1. Create GitHub OAuth App
1. GitHub → Settings → Developer settings → OAuth Apps → New OAuth App
2. Set callback URL: `http://localhost:8001/auth/github/callback`
3. Copy Client ID and Client Secret

### 2. Configure & Run

```bash
# Clone and setup
git clone <repo-url>
cd monster-main

# Create .env files
setup.bat          # Windows
# or manually copy backend/.env.example → backend/.env

# Edit backend/.env with your keys:
#   GROQ_API_KEY=...
#   GITHUB_CLIENT_ID=...
#   GITHUB_CLIENT_SECRET=...
#   JWT_SECRET_KEY=...  (any random string)

# Start everything
start.bat          # Windows
./start.sh         # Linux/Mac
```

### 3. Access
- Frontend: http://localhost:5173
- Backend API: http://localhost:8001
- API Docs: http://localhost:8001/docs

## Usage

1. Open http://localhost:5173
2. Login with GitHub
3. Enter a GitHub repository URL
4. Enter team name and leader name
5. Click **Run Agent**
6. View real-time fixes, timeline, and score

## API

### `POST /api/pipeline/run`
```json
{
  "repo_url": "https://github.com/user/repo",
  "team_name": "Team Name",
  "leader_name": "Leader Name",
  "retry_limit": 5
}
```

### `GET /api/pipeline/results/{run_id}`
Returns full results including fixes applied, timeline, and score breakdown.

## Scoring

| Component | Points |
|-----------|--------|
| Base score | 100 |
| Speed bonus (< 5 min) | +10 |
| Efficiency penalty (> 20 commits) | -2 per extra commit |

## Supported Bug Types

`LINTING` · `SYNTAX` · `LOGIC` · `TYPE_ERROR` · `IMPORT` · `INDENTATION`

## Project Structure

```
monster-main/
├── backend/
│   ├── agents/
│   │   └── pipeline_agent.py   # LangGraph multi-agent system
│   ├── utils/
│   │   ├── docker_sandbox.py   # Sandboxed execution (optional)
│   │   └── results_writer.py   # results.json generation
│   ├── results/                # Per-run JSON output
│   ├── main.py                 # FastAPI app + GitHub OAuth
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── services/api.js     # API client
│   │   └── App.jsx
│   └── package.json
├── setup.bat / start.bat / start.sh
└── README.md
```

## RIFT 2026 Compliance

- ✅ Multi-agent architecture (LangGraph)
- ✅ React dashboard with all required sections
- ✅ Branch naming: `TEAM_NAME_LEADER_NAME_AI_Fix`
- ✅ `results.json` generation per run
- ✅ Configurable retry limit (default: 5)
- ✅ Score calculation with speed bonus and efficiency penalty
- ✅ Bug type classification (6 types)
- ✅ CI/CD timeline visualization
- ✅ Commit message prefix: `[AI-AGENT]`
- ✅ GitHub OAuth authentication

## Team

**Team Jigyasa** — RIFT 2026

## License

MIT
