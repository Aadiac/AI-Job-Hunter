import json
import re
from .config import settings
from .ai import llm_available, llm_json

SKILLS = [
    "golang", "c++", "python", "java", "javascript", "typescript",
    "rest api", "microservices", "distributed systems", "concurrency",
    "linux", "docker", "kubernetes", "postgresql", "mysql", "redis",
    "mongodb", "grpc", "aws", "gcp", "gitlab ci", "ci/cd", "fastapi"
]


def tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-zA-Z0-9+#./-]+", (text or "").lower()))


def skill_present(skill: str, text: str) -> bool:
    pattern = r"(?<![\w+#./-])" + re.escape(skill).replace(r"\ ", r"\s+") + r"(?![\w+#./-])"
    return re.search(pattern, text or "", re.I) is not None


def heuristic_score(resume_text: str, description: str):
    r = resume_text or ""
    jd = description or ""
    jd_skills = [s for s in SKILLS if skill_present(s, jd)]
    matched = [s for s in jd_skills if skill_present(s, r)]
    missing = [s for s in jd_skills if not skill_present(s, r)]
    if jd_skills:
        score = round(100 * len(matched) / len(jd_skills))
        # Avoid overconfident 100% when the JD only exposes one or two known skills.
        if len(jd_skills) < 3:
            score = min(score, 80)
    else:
        rt, jt = tokens(r), tokens(jd)
        meaningful = [w for w in jt if len(w) > 4]
        overlap = len(rt.intersection(meaningful))
        # Keep the no-AI fallback conservative: common words alone should not imply a perfect match.
        score = min(70, round(100 * overlap / max(1, len(meaningful))))
    return score, matched, missing


async def score_job(resume_text: str, description: str):
    fast_score, fast_matched, fast_missing = heuristic_score(resume_text, description)

    # Stage 1: drop obvious mismatches without spending an LLM call.
    if fast_score < 30 or not await llm_available():
        return fast_score, fast_matched, fast_missing

    # Stage 2: LLM rubric scoring for shortlisted jobs.
    prompt = f"""You are an expert technical recruiter. Compare the candidate resume with the job description and return ONLY valid JSON.

Return JSON with these keys:
- skill_match: integer 0-100
- experience_fit: integer 0-100
- role_alignment: integer 0-100
- matched_skills: list of skills present in both resume and job
- missing_must_haves: list of critical requirements in the job that are absent from the resume
- overall_score: integer 0-100 weighted average (50% skill_match, 30% experience_fit, 20% role_alignment)

JOB DESCRIPTION:
{(description or "")[:6000]}

RESUME:
{(resume_text or "")[:8000]}
"""
    try:
        data = await llm_json(prompt)
        skill_match = int(data.get("skill_match", fast_score))
        experience_fit = int(data.get("experience_fit", fast_score))
        role_alignment = int(data.get("role_alignment", fast_score))
        skill_match = max(0, min(100, skill_match))
        experience_fit = max(0, min(100, experience_fit))
        role_alignment = max(0, min(100, role_alignment))
        overall = round(0.5 * skill_match + 0.3 * experience_fit + 0.2 * role_alignment)
        if "overall_score" in data:
            try:
                overall = max(0, min(100, int(data.get("overall_score"))))
            except (TypeError, ValueError):
                pass
        matched = data.get("matched_skills") if isinstance(data.get("matched_skills"), list) else fast_matched
        missing = data.get("missing_must_haves") if isinstance(data.get("missing_must_haves"), list) else fast_missing
        matched = [str(x) for x in matched]
        missing = [str(x) for x in missing]
        return overall, matched, missing
    except Exception:
        return fast_score, fast_matched, fast_missing
