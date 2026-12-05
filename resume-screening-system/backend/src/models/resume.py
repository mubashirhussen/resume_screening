from sqlalchemy import Column, Integer, String, Text
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()

class Resume(Base):
    __tablename__ = 'resumes'

    id = Column(Integer, primary_key=True, index=True)
    resume_text = Column(Text, nullable=False)
    extracted_skills = Column(String, nullable=True)
    candidate_name = Column(String, nullable=False)
    candidate_email = Column(String, nullable=False)