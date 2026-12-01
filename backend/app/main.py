from pathlib import Path
import asyncio
import re
import shutil
import fitz
from fastapi import FastAPI, Depends, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import desc
from .database import Base, engine, get_db
from .models import Job, Resume, ApplicationDraft
from .schemas import JobOut
from .matcher import score_job, heuristic_score
from .scraper import scan_sources, load_sources
from .ai import generate_email, llm_available
from .gmail_service import connect_gmail, create_draft, send_email
from .config import settings

Base.metadata.create_all(bind=engine)
app = FastAPI(title="AI Job Application Agent", version="1.0.0")
origins = [x.strip() for x in settings.backend_cors_origins.split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
UPLOADS = Path(__file__).resolve().parents[1] / "uploads"
UPLOADS.mkdir(exist_ok=True)

def current_resume(db):
    return db.query(Resume).order_by(desc(Resume.uploaded_at)).first()

def resume_attachment_name(applicant_name, job_title):
    def safe(value):
        value = re.sub(r"[^A-Za-z0-9._-]+", "_", (value or "").strip())
        return value.strip("_") or "file"
    name = safe(applicant_name) if applicant_name else "Resume"
    role = safe(job_title) if job_title else "Job"
    return f"{name}_{role}.pdf"

@app.get("/api/health")
async def health():
    return {"status": "ok", "llm_available": await llm_available()}

@app.get("/health")
async def health_alias():
    return {"status": "ok", "llm_available": await llm_available()}

@app.post("/api/resume")
async def upload_resume(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Please upload a PDF resume.")
    path = UPLOADS / "resume.pdf"
    with path.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    try:
        doc = fitz.open(path)
        text = "\n".join(page.get_text() for page in doc)
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"Could not read PDF: {exc}")
    if not text.strip():
        raise HTTPException(400, "No selectable text found in PDF. Please use a text-based PDF.")
    db.query(Resume).delete()
    resume = Resume(filename=file.filename, path=str(path), text=text)
    db.add(resume); db.commit()
    return {"filename": file.filename, "characters_extracted": len(text)}

@app.get("/api/resume")
def resume_status(db: Session = Depends(get_db)):
    resume = current_resume(db)
    return {"uploaded": bool(resume), "filename": resume.filename if resume else None}

@app.post("/api/jobs/scan")
async def scan_jobs(db: Session = Depends(get_db)):
    resume = current_resume(db)
    if not resume:
        raise HTTPException(400, "Upload your resume before scanning.")
    found = await scan_sources()
    added = 0
    new_items = [item for item in found
                 if not (item.get("external_id") and db.query(Job).filter_by(external_id=item["external_id"]).first())]
    results = await asyncio.gather(*[
        score_job(resume.text, item.get("description", "")) for item in new_items
    ], return_exceptions=True)
    for item, result in zip(new_items, results):
        if item.get("external_id") and db.query(Job).filter_by(external_id=item["external_id"]).first():
            continue
        if isinstance(result, Exception):
            score, matched, missing = heuristic_score(resume.text, item.get("description", ""))
        else:
            score, matched, missing = result
        job = Job(**item, match_score=score, matched_skills=", ".join(matched), missing_skills=", ".join(missing))
        db.add(job)
        try:
            db.flush()
            added += 1
        except IntegrityError:
            db.rollback()
    db.commit()
    return {"found": len(found), "added": added, "duplicates_skipped": len(found)-added}

@app.get("/api/jobs", response_model=list[JobOut])
def list_jobs(q: str = "", min_score: int = 0, status: str = "", db: Session = Depends(get_db)):
    query = db.query(Job)
    if q:
        query = query.filter((Job.title.ilike(f"%{q}%")) | (Job.company.ilike(f"%{q}%")))
    if min_score:
        query = query.filter(Job.match_score >= min_score)
    if status:
        query = query.filter(Job.status == status)
    return query.order_by(desc(Job.match_score), desc(Job.created_at)).limit(500).all()

@app.get("/api/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    return job

@app.post("/api/jobs/{job_id}/draft")
async def make_draft(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id); resume = current_resume(db)
    if not job: raise HTTPException(404, "Job not found")
    if not resume: raise HTTPException(400, "Upload resume first")
    subject, body = await generate_email(job, resume.text)
    draft = db.query(ApplicationDraft).filter_by(job_id=job_id).first()
    if draft:
        draft.subject, draft.body = subject, body
    else:
        draft = ApplicationDraft(job_id=job_id, subject=subject, body=body); db.add(draft)
    job.status = "draft_ready"
    db.commit()
    return {"subject": subject, "body": body}

@app.patch("/api/jobs/{job_id}/draft")
def update_draft(job_id: int, payload: dict, db: Session = Depends(get_db)):
    draft = db.query(ApplicationDraft).filter_by(job_id=job_id).first()
    if not draft:
        raise HTTPException(404, "Generate an email draft first")
    subject = payload.get("subject")
    body = payload.get("body")
    if not isinstance(subject, str) or not isinstance(body, str) or not subject.strip() or not body.strip():
        raise HTTPException(400, "Subject and body are required")
    draft.subject, draft.body = subject.strip(), body.strip()
    db.commit()
    return {"subject": draft.subject, "body": draft.body}

@app.post("/api/jobs/{job_id}/gmail-draft")
def gmail_draft(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id); draft = db.query(ApplicationDraft).filter_by(job_id=job_id).first()
    resume = current_resume(db)
    if not job or not draft: raise HTTPException(400, "Generate an email draft first")
    if not resume: raise HTTPException(400, "Upload resume first")
    if not job.email: raise HTTPException(400, "No email address extracted. Verify recipient and update source/job data.")
    try:
        attachment_name = resume_attachment_name(settings.applicant_name, job.title)
        draft_id = create_draft(job.email, draft.subject, draft.body, resume.path, attachment_name)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    draft.gmail_draft_id = draft_id
    job.status = "gmail_draft_created"
    db.commit()
    return {"gmail_draft_id": draft_id, "status": "created"}

@app.post("/api/jobs/{job_id}/gmail-send")
def gmail_send(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    draft = db.query(ApplicationDraft).filter_by(job_id=job_id).first()
    resume = current_resume(db)
    if not job or not draft:
        raise HTTPException(400, "Generate an email draft first")
    if not resume:
        raise HTTPException(400, "Upload resume first")
    if not job.email:
        raise HTTPException(400, "No email address extracted. Verify recipient and update source/job data.")
    try:
        attachment_name = resume_attachment_name(settings.applicant_name, job.title)
        message_id = send_email(job.email, draft.subject, draft.body, resume.path, attachment_name)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    draft.gmail_draft_id = message_id
    job.status = "applied"
    db.commit()
    return {"gmail_message_id": message_id, "status": "sent"}

@app.patch("/api/jobs/{job_id}/status")
def update_status(job_id: int, payload: dict, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    allowed = {"new", "shortlisted", "rejected", "draft_ready", "gmail_draft_created", "applied", "interview", "closed"}
    status = payload.get("status")
    if status not in allowed: raise HTTPException(400, f"Status must be one of {sorted(allowed)}")
    job.status = status; db.commit()
    return {"id": job.id, "status": job.status}

@app.get("/api/stats")
def stats(db: Session = Depends(get_db)):
    jobs = db.query(Job).all()
    return {"total": len(jobs), "high_match": sum(j.match_score >= 75 for j in jobs),
            "shortlisted": sum(j.status == "shortlisted" for j in jobs),
            "drafts": sum(bool(j.draft) for j in jobs), "applied": sum(j.status == "applied" for j in jobs)}

@app.get("/api/sources")
def sources():
    return load_sources()

@app.post("/api/gmail/connect")
def gmail_connect():
    if not (Path(__file__).resolve().parents[1] / "credentials.json").exists():
        raise HTTPException(400, "Place Google OAuth Desktop client JSON at backend/credentials.json first.")
    try:
        connect_gmail()
        return {"connected": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))
