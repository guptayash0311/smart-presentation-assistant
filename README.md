# Poised Coach

Real-time AI communication coach for browser meetings (Zoom / Meet / Teams web) with optional slide **topic coverage** tracking.

Chrome extension captures tab audio → Flask microservices transcribe and score delivery live → post-call report with longitudinal memory.

See [Plan.md](./Plan.md) for the full technical design.

## Architecture

```
extension (tabCapture + sidebar)
        │ WebSocket
        ▼
ingest-gateway :8001  ──► asr-service :8002
        │                      │
        └──────────► analysis-service :8004
        │                      │
        └──────────► report-service :8005
deck-ingest-service :8003  (PPTX/PDF → slide embeddings)
MongoDB + Redis
```

## Quick start

### 1. Virtual Environment & Dependencies

Create and activate a Python virtual environment:

**Linux / macOS:**
```bash
python3 -m venv venv
source venv/bin/activate
```

**Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

**Windows (Command Prompt):**
```cmd
python -m venv venv
venv\Scripts\activate.bat
```

Install dependencies and set up environment variables:

```bash
pip install -r requirements.txt
cp .env.example .env
```

API keys are optional for local demo:
- Without `DEEPGRAM_API_KEY` — ASR emits mock transcript lines as audio arrives
- Without `ANTHROPIC_API_KEY` — Tier 2 / tips use heuristics
- Without `OPENAI_API_KEY` — slide embeddings use a local hash embedder

### 2. Infrastructure

```bash
docker compose -f infra/docker-compose.yml up -d mongo redis
```

Or run the full stack in Docker:

```bash
docker compose -f infra/docker-compose.yml up --build
```

### 3. Backend (local processes)

**Linux / macOS (Bash):**
```bash
chmod +x infra/dev-start.sh infra/dev-stop.sh
./infra/dev-start.sh
curl http://localhost:8001/health
```

**Windows (PowerShell):**
```powershell
.\infra\dev-start.ps1
Invoke-RestMethod http://localhost:8001/health
```

To stop local background services:
- **Linux/macOS:** `./infra/dev-stop.sh`
- **Windows:** `.\infra\dev-stop.ps1`

### 4. Chrome extension

1. Open `chrome://extensions`
2. Enable **Developer mode**
3. **Load unpacked** → select the `extension/` folder
4. Open a Meet / Zoom web / Teams web tab
5. Click the Poised icon → set User ID → optionally upload a PPTX/PDF → **Start coaching**
6. Allow tab audio capture when prompted

Live metrics appear in the popup and as a floating sidebar on the meeting page. End the session to generate a scorecard + tips.

## Services

| Service | Port | Role |
|---|---|---|
| ingest-gateway | 8001 | Session auth, WS bridge, score fan-out |
| asr-service | 8002 | Deepgram streaming STT (or mock) |
| deck-ingest-service | 8003 | PPTX/PDF parse + embeddings |
| analysis-service | 8004 | Tier 1 fillers/WPM + Tier 2 LLM + coverage |
| report-service | 8005 | Post-call scorecard + longitudinal profile |

## Privacy

- Raw audio is streamed for transcription and **not stored**
- Session documents keep transcript text + derived metrics only
- Product copy should state that transcripts are processed on your servers (do not claim “fully local”)

## Tests

```bash
pytest tests/ -q
```

## Repo layout

```
/extension          Chrome MV3 extension
/services/*         Flask microservices
/shared             Pydantic models, config, embeddings
/infra              Docker + local start scripts
/tests
```
