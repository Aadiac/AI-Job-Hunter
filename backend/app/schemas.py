from pydantic import BaseModel, ConfigDict

class JobOut(BaseModel):
    id: int
    source: str
    title: str
    company: str
    location: str
    url: str
    email: str
    description: str
    match_score: int
    matched_skills: str
    missing_skills: str
    status: str
    model_config = ConfigDict(from_attributes=True)

class DraftOut(BaseModel):
    subject: str
    body: str
    gmail_draft_id: str = ""
