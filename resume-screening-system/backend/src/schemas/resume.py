from pydantic import BaseModel
from typing import List, Optional

class ResumeBase(BaseModel):
    resume_text: str
    extracted_skills: List[str]

class ResumeCreate(ResumeBase):
    pass

class Resume(ResumeBase):
    id: int

    class Config:
        orm_mode = True

class ResumeScreeningResult(BaseModel):
    resume_id: int
    job_id: int
    score: float
    matched_skills: List[str]
    feedback: Optional[str] = None

    class Config:
        orm_mode = True