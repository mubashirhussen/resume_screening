from fastapi import APIRouter, HTTPException
from typing import List
from ..schemas.job import JobCreate, JobResponse
from ..services.job_service import JobService

router = APIRouter()
job_service = JobService()

@router.post("/jobs/", response_model=JobResponse)
async def create_job(job: JobCreate):
    try:
        return await job_service.create_job(job)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/jobs/", response_model=List[JobResponse])
async def get_jobs():
    try:
        return await job_service.get_jobs()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))