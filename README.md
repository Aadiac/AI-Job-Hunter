# AI Job Application Agent

A local-first MVP for collecting jobs, matching them against your resume, generating tailored application emails, reviewing applications, and creating Gmail drafts.

## Features
- FastAPI backend + React dashboard
- PostgreSQL via Docker Compose (SQLite fallback for local development)
- Resume PDF upload and text extraction
- Configurable RSS and HTML job sources
- Duplicate detection
- Explainable keyword-based matching (works without an AI key)
- Optional OpenAI-compatible LLM email generation
- Gmail OAuth integration to create drafts with PDF attachments
- Human approval workflow: the app creates drafts; it does not send automatically
- APScheduler background scans

## Quick start

### 1. Requirements
- Python 3.11+
- Node.js 20+
- Docker Desktop (recommended)

### 2. Configure
```bash
cp .env.example .env
```
Set `DATABASE_URL` to the Docker PostgreSQL URL, or leave the SQLite default for local development.
Set `OPENAI_API_KEY` only if you want LLM-generated email drafts.

### 3. Start database
```bash
docker compose up -d db
```

### 4. Backend
```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
API docs: http://localhost:8000/docs

### 5. Frontend
In another terminal:
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:5173

## First use
1. Open Settings and upload your PDF resume.
2. Add job sources in `backend/sources.json`.
3. Click **Scan jobs**.
4. Review scores and job descriptions.
5. Generate an email draft for a suitable job.
6. Configure Gmail OAuth (below) and create a Gmail draft.

## Configure sources

`backend/sources.json` supports:
```json
[
  {
    "name": "Example RSS",
    "type": "rss",
    "url": "https://example.com/jobs.rss",
    "enabled": true
  },
  {
    "name": "Example HTML",
    "type": "html",
    "url": "https://example.com/careers",
    "enabled": true,
    "selectors": {
      "items": ".job-card",
      "title": ".job-title",
      "company": ".company",
      "location": ".location",
      "description": ".description",
      "link": "a"
    }
  }
]
```
HTML selectors are site-specific. Use RSS or official APIs where available. Only automate access permitted by the website's terms and robots rules; do not bypass login, CAPTCHA, paywalls, or anti-bot controls.

## Gmail OAuth
1. Create a Google Cloud project and enable Gmail API.
2. Configure OAuth consent screen.
3. Create an OAuth Client ID of type **Desktop app**.
4. Download the client secret JSON to `backend/credentials.json`.
5. In the app, use **Connect Gmail** (or call `POST /api/gmail/connect`).
6. Complete the browser consent flow. Token is stored locally at `backend/token.json`.

The requested Gmail scope is `gmail.compose`, which permits draft creation. This MVP does not send email automatically.

## API overview
- `POST /api/resume` upload PDF
- `GET /api/resume` resume status
- `POST /api/jobs/scan` scan configured sources
- `GET /api/jobs` list jobs
- `GET /api/jobs/{id}` job details
- `POST /api/jobs/{id}/draft` generate email draft
- `POST /api/jobs/{id}/gmail-draft` create Gmail draft with resume attachment
- `PATCH /api/jobs/{id}/status` update tracking status
- `GET /api/stats` dashboard metrics
- `GET /api/sources` list sources

## Notes
- Match scores are heuristic, not a probability of getting hired.
- Email addresses are extracted from visible job text where possible. Verify recipient, role, and attachment before sending.
- Gmail draft creation is deliberately separate from sending.
- Keep `.env`, `credentials.json`, `token.json`, uploaded resumes, and database files private.
