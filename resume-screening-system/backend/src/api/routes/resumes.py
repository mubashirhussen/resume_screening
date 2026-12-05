from fastapi import APIRouter, UploadFile, File, HTTPException
from typing import List
from ..schemas.resume import ResumeCreate, ResumeResponse
from ..services.resume_service import ResumeService

router = APIRouter()
resume_service = ResumeService()

@router.post("/resumes/upload", response_model=ResumeResponse)
async def upload_resume(file: UploadFile = File(...)):
    if not file.filename.endswith('.pdf'):
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")
    
    resume_data = await resume_service.process_resume(file)
    return resume_data

@router.get("/resumes/{resume_id}", response_model=ResumeResponse)
async def get_resume(resume_id: int):
    resume = await resume_service.get_resume(resume_id)
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return resume

@router.get("/resumes", response_model=List[ResumeResponse])
async def list_resumes():
    resumes = await resume_service.list_resumes()
    return resumes