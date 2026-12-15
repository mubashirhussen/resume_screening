from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import auth, portal, profile, screening
from .config import WORKSPACE_DIR, settings

app = FastAPI(title=settings.APP_NAME)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(portal.router)
app.include_router(screening.router)

dashboard_dir = Path(WORKSPACE_DIR) / "Dashboard"


def _serve_dashboard_file(filename: str, media_type: Optional[str] = None):
    target = dashboard_dir / filename
    if not target.exists():
        raise HTTPException(status_code=404, detail="Page not found.")
    return FileResponse(str(target), media_type=media_type)


@app.get("/")
def read_root():
    if (dashboard_dir / "index.html").exists():
        return _serve_dashboard_file("index.html")
    return {"message": "Welcome to Nexus Hire — Resume Screening API"}


@app.get("/styles", include_in_schema=False)
def serve_styles():
    return _serve_dashboard_file("dashboard.css", media_type="text/css")


@app.get("/login", include_in_schema=False)
def serve_login():
    return _serve_dashboard_file("login.html")


@app.get("/register", include_in_schema=False)
@app.get("/register/recruiter", include_in_schema=False)
@app.get("/register/applicant", include_in_schema=False)
def serve_register():
    return _serve_dashboard_file("register.html")


@app.get("/forgot-password", include_in_schema=False)
def serve_forgot_password():
    return _serve_dashboard_file("forgot-password.html")


@app.get("/verify-email", include_in_schema=False)
def serve_verify_email():
    return _serve_dashboard_file("verify-email.html")


@app.get("/dashboard", include_in_schema=False)
@app.get("/post-job", include_in_schema=False)
@app.get("/manage-jobs", include_in_schema=False)
@app.get("/applications", include_in_schema=False)
@app.get("/screen-candidates", include_in_schema=False)
@app.get("/shortlisted", include_in_schema=False)
@app.get("/results", include_in_schema=False)
@app.get("/candidate-detail", include_in_schema=False)
@app.get("/job-posting", include_in_schema=False)
@app.get("/job-postings", include_in_schema=False)
@app.get("/job posting", include_in_schema=False)
@app.get("/settings", include_in_schema=False)
@app.get("/profile", include_in_schema=False)
def serve_recruiter_workspace():
    return _serve_dashboard_file("dashboard.html")


@app.get("/applicant", include_in_schema=False)
@app.get("/browse-jobs", include_in_schema=False)
@app.get("/job-details", include_in_schema=False)
@app.get("/open-roles", include_in_schema=False)
@app.get("/my-applications", include_in_schema=False)
@app.get("/saved-jobs", include_in_schema=False)
@app.get("/my-resume", include_in_schema=False)
@app.get("/notifications", include_in_schema=False)
@app.get("/applicant/profile", include_in_schema=False)
@app.get("/applicant/settings", include_in_schema=False)
def serve_applicant_workspace():
    return _serve_dashboard_file("applicant.html")


_LEGACY_HTML_REDIRECTS = {
    "/dashboard/index.html": "/",
    "/dashboard/login.html": "/login",
    "/dashboard/register.html": "/register",
    "/dashboard/forgot-password.html": "/forgot-password",
    "/dashboard/verify-email.html": "/verify-email",
    "/dashboard/dashboard.html": "/dashboard",
    "/dashboard/applicant.html": "/applicant",
}


@app.get("/dashboard/index.html", include_in_schema=False)
@app.get("/dashboard/login.html", include_in_schema=False)
@app.get("/dashboard/register.html", include_in_schema=False)
@app.get("/dashboard/forgot-password.html", include_in_schema=False)
@app.get("/dashboard/verify-email.html", include_in_schema=False)
@app.get("/dashboard/dashboard.html", include_in_schema=False)
@app.get("/dashboard/applicant.html", include_in_schema=False)
def redirect_legacy_html_urls(request: Request):
    target = _LEGACY_HTML_REDIRECTS.get(request.url.path, "/")
    if request.url.query:
        target = f"{target}?{request.url.query}"
    return RedirectResponse(url=target, status_code=307)


if dashboard_dir.exists():
    app.mount("/dashboard", StaticFiles(directory=str(dashboard_dir), html=True), name="dashboard")
