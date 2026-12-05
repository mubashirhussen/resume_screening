import io
import zipfile
from xml.sax.saxutils import escape

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas


def _pdf_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 740, text)
    c.save()
    return buf.getvalue()


def _docx_bytes(lines: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{escape(ln)}</w:t></w:r></w:p>" for ln in lines)
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _image_resume_bytes(lines: list[str]) -> bytes:
    img = Image.new("RGB", (900, 300), "white")
    draw = ImageDraw.Draw(img)
    y = 30
    for ln in lines:
        draw.text((30, y), ln, fill="black")
        y += 45
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_upload_resume_batch(client: TestClient, recruiter_headers: dict):
    valid_pdf = _pdf_bytes("Experienced engineer with Python, FastAPI, SQL, and React skills.")
    response = client.post(
        "/api/screening/resumes/upload",
        headers=recruiter_headers,
        files=[("files", ("engineer.pdf", valid_pdf, "application/pdf"))],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["uploaded_count"] == 1
    assert data["skipped_count"] == 0
    assert data["candidates"][0]["candidate_id"] == "engineer"


def test_upload_any_format_text_image_rtf_html_docx_and_zip(client: TestClient, recruiter_headers: dict):
    docx_ok = _docx_bytes(
        [
            "Name: Priya Nair",
            "Qualification: Master's in Data Science",
            "Experience: 5 years of experience",
            "Skills: Python, SQL, Machine Learning, TensorFlow",
        ]
    )
    pdf_ok = _pdf_bytes("Name: Arjun Rao - Python, FastAPI, Docker, SQL, 3 years of experience")
    txt_ok = b"Name: Maya Lin\nQualification: Bachelor's in Computer Science\nSkills: Python, SQL, Git, REST APIs\nExperience: 2 years of experience"
    html_ok = b"<html><body><h1>Samir Patel</h1><p>Python, SQL, Flask, Docker, 4 years of experience</p></body></html>"
    rtf_ok = rb"{\rtf1\ansi {\b Rohan Das}\par Skills: Python, Django, PostgreSQL, Git\par 3 years of experience}"
    img_ok = _image_resume_bytes(
        [
            "Name: Vikram Sen",
            "Skills: Python, SQL, Machine Learning",
            "Experience: 4 years of experience",
        ]
    )

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("priya.docx", docx_ok)
        zf.writestr("priya_dup.docx", docx_ok)
        zf.writestr("arjun.pdf", pdf_ok)
        zf.writestr("maya.txt", txt_ok)
        zf.writestr("broken.pdf", b"%PDF-1.4 invalid")

    resp = client.post(
        "/api/screening/screen",
        headers=recruiter_headers,
        data={
            "job_description": "Senior Data Scientist with Python, SQL, Machine Learning, TensorFlow.",
            "required_skills": "Python, SQL, Machine Learning, TensorFlow",
        },
        files=[
            ("files", ("candidates.zip", zip_buf.getvalue(), "application/zip")),
            ("files", ("samir.html", html_ok, "text/html")),
            ("files", ("rohan.rtf", rtf_ok, "application/rtf")),
            ("files", ("vikram.png", img_ok, "image/png")),
        ],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["processed_count"] == 6
    assert body["skipped_count"] == 2

    by_id = {c["candidate_id"]: c for c in body["ranked_candidates"]}
    assert by_id["priya"]["extraction_method"] == "docx_text"
    assert by_id["arjun"]["extraction_method"] == "pdf_text"
    assert by_id["maya"]["extraction_method"] == "plain_text"
    assert by_id["samir"]["extraction_method"] == "html_text"
    assert by_id["rohan"]["extraction_method"] == "rtf_text"
    assert by_id["vikram"]["extraction_method"] == "ocr_image"
    assert "Python" in by_id["vikram"]["matched_skills"]


def test_unreadable_binary_and_corrupt_docx_skipped(client: TestClient, recruiter_headers: dict):
    binary_blob = bytes(range(256)) * 2
    response = client.post(
        "/api/screening/resumes/upload",
        headers=recruiter_headers,
        files=[
            ("files", ("app.bin", binary_blob, "application/octet-stream")),
            ("files", ("bad.docx", b"not a zip", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["uploaded_count"] == 0
    assert data["skipped_count"] == 2
    statuses = {s["filename"]: s["status"] for s in data["skipped_files"]}
    assert statuses["app.bin"] == "unreadable"
    assert statuses["bad.docx"] == "corrupted"
