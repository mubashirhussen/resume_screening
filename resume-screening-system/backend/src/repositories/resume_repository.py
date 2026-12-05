from sqlalchemy.orm import Session
from models.resume import Resume
from schemas.resume import ResumeCreate, ResumeUpdate

class ResumeRepository:
    def __init__(self, db: Session):
        self.db = db

    def create_resume(self, resume: ResumeCreate) -> Resume:
        db_resume = Resume(**resume.dict())
        self.db.add(db_resume)
        self.db.commit()
        self.db.refresh(db_resume)
        return db_resume

    def get_resume(self, resume_id: int) -> Resume:
        return self.db.query(Resume).filter(Resume.id == resume_id).first()

    def update_resume(self, resume_id: int, resume: ResumeUpdate) -> Resume:
        db_resume = self.get_resume(resume_id)
        if db_resume:
            for key, value in resume.dict(exclude_unset=True).items():
                setattr(db_resume, key, value)
            self.db.commit()
            self.db.refresh(db_resume)
        return db_resume

    def delete_resume(self, resume_id: int) -> bool:
        db_resume = self.get_resume(resume_id)
        if db_resume:
            self.db.delete(db_resume)
            self.db.commit()
            return True
        return False

    def get_all_resumes(self) -> list[Resume]:
        return self.db.query(Resume).all()