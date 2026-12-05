from typing import List
from sqlalchemy.orm import Session
from ..models.resume import Resume
from ..repositories.resume_repository import ResumeRepository
from ..schemas.resume import ResumeCreate, ResumeUpdate

class ResumeService:
    def __init__(self, db: Session):
        self.db = db
        self.resume_repository = ResumeRepository(db)

    def create_resume(self, resume_data: ResumeCreate) -> Resume:
        return self.resume_repository.create(resume_data)

    def get_resume(self, resume_id: int) -> Resume:
        return self.resume_repository.get(resume_id)

    def update_resume(self, resume_id: int, resume_data: ResumeUpdate) -> Resume:
        return self.resume_repository.update(resume_id, resume_data)

    def delete_resume(self, resume_id: int) -> None:
        self.resume_repository.delete(resume_id)

    def list_resumes(self) -> List[Resume]:
        return self.resume_repository.list_all()