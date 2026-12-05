from sqlalchemy.orm import Session
from models.job import Job
from schemas.job import JobCreate, JobUpdate

class JobService:
    def __init__(self, db: Session):
        self.db = db

    def create_job(self, job: JobCreate) -> Job:
        db_job = Job(**job.dict())
        self.db.add(db_job)
        self.db.commit()
        self.db.refresh(db_job)
        return db_job

    def get_job(self, job_id: int) -> Job:
        return self.db.query(Job).filter(Job.id == job_id).first()

    def get_all_jobs(self) -> list[Job]:
        return self.db.query(Job).all()

    def update_job(self, job_id: int, job_update: JobUpdate) -> Job:
        db_job = self.get_job(job_id)
        if db_job:
            for key, value in job_update.dict(exclude_unset=True).items():
                setattr(db_job, key, value)
            self.db.commit()
            self.db.refresh(db_job)
        return db_job

    def delete_job(self, job_id: int) -> bool:
        db_job = self.get_job(job_id)
        if db_job:
            self.db.delete(db_job)
            self.db.commit()
            return True
        return False