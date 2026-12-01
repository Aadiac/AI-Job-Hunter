import asyncio
import httpx, json, re, time
from .config import settings

_llm_semaphore = asyncio.Semaphore(4)

# Cache the (possibly slow) reachability probe so request paths stay snappy.
_llm_cache: dict = {"value": None, "expires": 0.0, "base": None, "key": None}


def _configured() -> bool:
    base = (settings.openai_base_url or "").lower()
    if settings.openai_api_key:
        return True
    return "localhost" in base or "127.0.0.1" in base or ":11434" in base


async def llm_available() -> bool:
    # Fast path: if not even configured as a local/ollama-style endpoint, skip.
    if not _configured():
        return False

    # Reuse a recent probe result when config hasn't changed.
    now = time.monotonic()
    if (
        _llm_cache["value"] is not None
        and _llm_cache["expires"] > now
        and _llm_cache["base"] == settings.openai_base_url
        and _llm_cache["key"] == settings.openai_api_key
    ):
        return _llm_cache["value"]

    value = await _probe_llm()
    _llm_cache.update(
        value=value,
        expires=now + 30.0,
        base=settings.openai_base_url,
        key=settings.openai_api_key,
    )
    return value


async def _probe_llm() -> bool:
    base = (settings.openai_base_url or "").rstrip("/")
    if not base:
        return False
    headers = {}
    if settings.openai_api_key:
        headers["Authorization"] = f"Bearer {settings.openai_api_key}"
    # Try the OpenAI-compatible models endpoint first, then Ollama's native tags endpoint.
    urls = [base + "/models"]
    if ":11434" in base or "11434" in base:
        # Ollama often serves /api/tags even when /v1/models is flaky.
        root = base.split("/v1")[0].rstrip("/")
        urls.append(root + "/api/tags")
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            for url in urls:
                try:
                    r = await client.get(url, headers=headers)
                    if r.status_code < 500:
                        return True
                except Exception:
                    continue
    except Exception:
        pass
    return False

def _parse_json_content(content: str) -> dict:
    content = content.strip()
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```$", "", content)
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, re.S)
        if not match:
            raise
        return json.loads(match.group(0))

async def generate_email(job, resume_text):
    applicant = (settings.applicant_name or "").strip()
    applicant_email = (settings.applicant_email or "").strip()
    applicant_phone = (settings.applicant_phone or "").strip()
    applicant_website = (settings.applicant_website or "").strip()
    signature = applicant or "the applicant"
    contact_lines = [signature]
    if applicant_email:
        contact_lines.append(applicant_email)
    if applicant_phone:
        contact_lines.append(applicant_phone)
    if applicant_website:
        contact_lines.append(applicant_website)
    signature_block = "\n".join(contact_lines)
    matched = getattr(job, "matched_skills", "") or ""
    missing = getattr(job, "missing_skills", "") or ""
    prompt = f'''Write a tailored, natural-sounding job application email. Do not invent experience,
years, achievements, or skills. Use only facts supported by the resume. If the job asks
for something absent from the resume, do not claim it. Return JSON with subject and body.
Use the exact job title and company name provided below; do not leave placeholders.

Make it organic and specific: reference concrete requirements/skills from the job description
and connect them to relevant experience or technologies present in the resume. Keep it
professional but human (2-3 short paragraphs), not generic. If a requirement is missing
from the resume, do not claim it; you may briefly note willingness to learn.

Matched skills: {matched}
Missing/unclear skills: {missing}

Sign the email as:
{signature_block}

JOB TITLE: {job.title}
COMPANY: {job.company}
JOB DESCRIPTION: {job.description[:3000]}
RESUME: {resume_text[:4000]}
'''
    if await llm_available():
        headers = {"Content-Type": "application/json"}
        if settings.openai_api_key:
            headers["Authorization"] = f"Bearer {settings.openai_api_key}"
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    settings.openai_base_url.rstrip("/") + "/chat/completions",
                    headers=headers,
                    json={
                        "model": settings.openai_model,
                        "temperature": 0.3,
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )
                response.raise_for_status()
                data = _parse_json_content(response.json()["choices"][0]["message"]["content"])
                subject = str(data["subject"]).replace("{job.title}", job.title).replace("{job.company}", job.company)
                body = str(data["body"]).replace("{job.title}", job.title).replace("{job.company}", job.company)
                return subject, body
        except Exception:
            pass

    # Useful no-key fallback, grounded only in available resume text.
    applicant = (settings.applicant_name or "Applicant").strip()
    applicant_email = (settings.applicant_email or "").strip()
    applicant_phone = (settings.applicant_phone or "").strip()
    applicant_website = (settings.applicant_website or "").strip()
    matched = (getattr(job, "matched_skills", "") or "").strip()
    subject = f"Application for {job.title} – {job.company}"
    skills_line = f"My experience with {matched} aligns with the requirements outlined in your posting. " if matched else ""
    contact_lines = [applicant]
    if applicant_email:
        contact_lines.append(applicant_email)
    if applicant_phone:
        contact_lines.append(applicant_phone)
    if applicant_website:
        contact_lines.append(applicant_website)
    signature_block = "\n".join(contact_lines)
    body = (f"Dear Hiring Team,\n\nI am writing to express my interest in the {job.title} "
            f"position at {job.company}. {skills_line}"
            f"I would appreciate the opportunity to discuss how my background may align with your needs.\n\n"
            f"Please find my resume attached for your consideration.\n\n"
            f"Best regards,\n{signature_block}")
    return subject, body

async def llm_json(prompt: str) -> dict:
    if not await llm_available():
        raise RuntimeError("No LLM configured")
    async with _llm_semaphore:
        headers = {"Content-Type": "application/json"}
        if settings.openai_api_key:
            headers["Authorization"] = f"Bearer {settings.openai_api_key}"
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(
                settings.openai_base_url.rstrip("/") + "/chat/completions",
                headers=headers,
                json={
                    "model": settings.openai_model,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        return _parse_json_content(content)