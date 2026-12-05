def validate_resume_data(resume_data):
    if not isinstance(resume_data, dict):
        raise ValueError("Resume data must be a dictionary.")
    
    required_fields = ['name', 'email', 'phone', 'skills', 'experience']
    for field in required_fields:
        if field not in resume_data:
            raise ValueError(f"Missing required field: {field}")

    if not isinstance(resume_data['skills'], list):
        raise ValueError("Skills must be a list.")

    if not isinstance(resume_data['experience'], list):
        raise ValueError("Experience must be a list.")

def validate_job_data(job_data):
    if not isinstance(job_data, dict):
        raise ValueError("Job data must be a dictionary.")
    
    required_fields = ['title', 'description', 'requirements']
    for field in required_fields:
        if field not in job_data:
            raise ValueError(f"Missing required field: {field}")

    if not isinstance(job_data['requirements'], list):
        raise ValueError("Requirements must be a list.")

def validate_user_data(user_data):
    if not isinstance(user_data, dict):
        raise ValueError("User data must be a dictionary.")
    
    required_fields = ['username', 'password', 'email']
    for field in required_fields:
        if field not in user_data:
            raise ValueError(f"Missing required field: {field}")

    if not isinstance(user_data['username'], str) or not user_data['username']:
        raise ValueError("Username must be a non-empty string.")

    if not isinstance(user_data['password'], str) or not user_data['password']:
        raise ValueError("Password must be a non-empty string.")

    if not isinstance(user_data['email'], str) or '@' not in user_data['email']:
        raise ValueError("Email must be a valid email address.")