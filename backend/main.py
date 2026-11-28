from fastapi import FastAPI, Depends, HTTPException, status, Response, Cookie, Body, File, Form, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text, func, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, date
from pathlib import Path
from typing import Optional, List
import hashlib
import os
import json
import secrets
import uuid as _uuid
import models, schemas, auth, email_service
from database import get_db, engine

# Create any newly declared tables before serving requests.
models.Base.metadata.create_all(bind=engine)
# Additive migrations keep older SQLite databases compatible with current user fields.
user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
if "role" not in user_columns:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(20)"))
if "email_verification_expires" not in user_columns:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE users ADD COLUMN email_verification_expires DATETIME"))
if "profile_picture_key" not in user_columns:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE users ADD COLUMN profile_picture_key VARCHAR(255)"))
# Add application details to student enrollment records created by earlier versions.
enrollment_columns = {column["name"] for column in inspect(engine).get_columns("student_enrollments")}
with engine.begin() as connection:
    if "date_of_birth" not in enrollment_columns:
        connection.execute(text("ALTER TABLE student_enrollments ADD COLUMN date_of_birth DATE"))
    if "note" not in enrollment_columns:
        connection.execute(text("ALTER TABLE student_enrollments ADD COLUMN note TEXT"))
# Add teacher assignment fields to memberships and invitations created by earlier versions.
for table_name in ("school_memberships", "invitations"):
    existing_columns = {column["name"] for column in inspect(engine).get_columns(table_name)}
    with engine.begin() as connection:
        for column_name, column_type in (
            ("teacher_role", "VARCHAR(30)"),
            ("form_class_id", "VARCHAR"),
            ("subject_ids", "TEXT"),
        ):
            if column_name not in existing_columns:
                connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"))
# Add file metadata and topic columns used by teacher class materials.
material_columns = {column["name"] for column in inspect(engine).get_columns("class_materials")}
with engine.begin() as connection:
    for column_name in ("file_name", "file_path", "storage_key", "topic"):
        if column_name not in material_columns:
            connection.execute(text(f"ALTER TABLE class_materials ADD COLUMN {column_name} TEXT"))
# Add the assessment topic column for existing databases.
assessment_columns = {column["name"] for column in inspect(engine).get_columns("assessments")}
if "topic" not in assessment_columns:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE assessments ADD COLUMN topic TEXT"))

# Store uploaded class PDFs and profile pictures locally by default; deployments can override these directories.
MATERIAL_UPLOAD_DIR = Path(
    os.getenv("MATERIAL_STORAGE_DIR", str(Path(__file__).resolve().parent / "uploads" / "class-materials"))
).resolve()
APPLICATION_DOCUMENT_DIR = Path(os.getenv("APPLICATION_DOCUMENT_STORAGE_DIR", str(Path(__file__).resolve().parent / "uploads" / "application-documents"))).resolve()
APPLICATION_DOCUMENT_MAX_BYTES = 10 * 1024 * 1024
PROFILE_PICTURE_DIR = Path(
    os.getenv("PROFILE_PICTURE_STORAGE_DIR", str(Path(__file__).resolve().parent / "uploads" / "teacher-profile-pictures"))
).resolve()


# Resolves a safe stored profile-picture path.
def _teacher_profile_picture_path(storage_key: str) -> Path:
    if not storage_key or Path(storage_key).name != storage_key or storage_key in (".", ".."):
        raise HTTPException(status_code=404, detail="Profile picture not found")
    path = (PROFILE_PICTURE_DIR / storage_key).resolve()
    if path.parent != PROFILE_PICTURE_DIR:
        raise HTTPException(status_code=404, detail="Profile picture not found")
    return path


# Resolves an application storage key without accepting a caller-controlled path.
def _application_document_path(storage_key: str) -> Path:
    if not storage_key or Path(storage_key).name != storage_key or storage_key in (".", ".."):
        raise HTTPException(status_code=404, detail="Application document not found")
    path = (APPLICATION_DOCUMENT_DIR / storage_key).resolve()
    if path.parent != APPLICATION_DOCUMENT_DIR:
        raise HTTPException(status_code=404, detail="Application document not found")
    return path
# Resolves a safe stored class-material path.
def _material_storage_path(storage_key: str) -> Path:
    # Treat the database value as an opaque key, never as a caller-controlled path.
    if not storage_key or Path(storage_key).name != storage_key or storage_key in (".", ".."):
        raise HTTPException(status_code=404, detail="Material PDF not found")
    path = (MATERIAL_UPLOAD_DIR / storage_key).resolve()
    if path.parent != MATERIAL_UPLOAD_DIR:
        raise HTTPException(status_code=404, detail="Material PDF not found")
    return path

# Builds the public URL for an email action from configured app deployment settings.
def _email_action_url(page: str, token: str) -> str:
    base_url = os.getenv("APP_PUBLIC_URL", "http://localhost:5500").rstrip("/")
    from urllib.parse import urlencode
    return f"{base_url}/{page}?{urlencode({'token': token})}"


# Sends a verification message without exposing tokens in API responses or logs.
def _send_verification_email(user, token: str) -> None:
    link = _email_action_url("verify-email.html", token)
    text_body = f"Hello {user.first_name},\n\nVerify your S-SPACE email using this one-time link (expires in 24 hours):\n{link}\n\nIf you did not create this account, ignore this message."
    html_body = f'<p>Hello,</p><p><a href="{link}">Verify your S-SPACE email</a>. This one-time link expires in 24 hours.</p><p>If you did not create this account, ignore this message.</p>'
    email_service.send_email(user.email, "Verify your S-SPACE email", text_body, html_body)


# Sends a time-limited password reset message through configured SMTP.
def _send_password_reset_email(user, token: str) -> None:
    link = _email_action_url("reset-password.html", token)
    text_body = f"Hello {user.first_name},\n\nReset your S-SPACE password using this one-time link (expires in one hour):\n{link}\n\nIf you did not request a reset, ignore this message."
    html_body = f'<p>Hello,</p><p><a href="{link}">Reset your S-SPACE password</a>. This one-time link expires in one hour.</p><p>If you did not request a reset, ignore this message.</p>'
    email_service.send_email(user.email, "Reset your S-SPACE password", text_body, html_body)

# Production startup requires a working TLS-protected mail transport for verification and recovery links.
if os.getenv("APP_ENV", "development").lower() in ("prod", "production"):
    email_service.validate_configuration()
app = FastAPI(title="School App MVP")

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500", "http://127.0.0.1:5500"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Accept bearer tokens when present; the dependency also supports the HTTP-only access cookie.
security = HTTPBearer(auto_error=False)


# Validates the access token and loads its user.
def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    access_token_cookie: Optional[str] = Cookie(None),
    db: Session = Depends(get_db)
):
    token = None
    if credentials:
        token = credentials.credentials
    elif access_token_cookie:
        token = access_token_cookie

    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    payload = auth.decode_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid token")

    user = db.query(models.User).filter(models.User.id == payload.get("user_id")).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return user


# Loads the token user when a valid token is present.
def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    access_token_cookie: Optional[str] = Cookie(None),
    db: Session = Depends(get_db),
):
    token = credentials.credentials if credentials else access_token_cookie
    if not token:
        return None
    payload = auth.decode_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = db.query(models.User).filter(models.User.id == payload.get("user_id")).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


# GET /: Returns a short response to confirm the API is available.
@app.get("/")
def root():
    return {"message": "School App API"}


# ---------- Phase 2: Authentication ----------

# POST /auth/register: Creates a user account and returns its initial session tokens.
@app.post("/auth/register")
def register(user_data: schemas.UserRegister, response: Response, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(models.User.email == user_data.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    if user_data.password != user_data.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match")

    token = secrets.token_urlsafe(32)
    user = models.User(
        first_name=user_data.first_name,
        last_name=user_data.last_name,
        role=user_data.role,
        email=user_data.email,
        phone=user_data.phone,
        password_hash=auth.hash_password(user_data.password),
        email_verification_token=token,
        email_verification_expires=datetime.utcnow() + timedelta(hours=24),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    verification_email_sent = False
    try:
        _send_verification_email(user, token)
        verification_email_sent = True
    except email_service.EmailDeliveryError:
        pass

    access_token, refresh_token = auth.create_tokens(user.id, user.role)
    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=60*60, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=60*60*24*7, path="/")

    return {"user": {"id": user.id, "first_name": user.first_name, "last_name": user.last_name, "name": f"{user.first_name} {user.last_name}", "email": user.email, "role": user.role, "email_verified": bool(user.email_verified)}, "access_token": access_token, "refresh_token": refresh_token, "verification_email_sent": verification_email_sent}


# POST /auth/verify-email: Marks the account email as verified when its token is valid.
@app.post("/auth/verify-email", response_model=schemas.MessageResponse)
def verify_email(data: schemas.EmailVerify, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email_verification_token == data.token).first()
    if not user or not user.email_verification_expires or user.email_verification_expires < datetime.utcnow():
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    user.email_verified = True
    user.email_verification_token = None
    user.email_verification_expires = None
    db.commit()
    return {"message": "Email verified successfully."}


# POST /auth/resend-verification: Resends an email verification link without revealing account existence.
@app.post("/auth/resend-verification", response_model=schemas.MessageResponse)
def resend_verification(data: schemas.ForgotPassword, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(func.lower(models.User.email) == str(data.email).lower()).first()
    if user and not user.email_verified:
        token = secrets.token_urlsafe(32)
        user.email_verification_token = token
        user.email_verification_expires = datetime.utcnow() + timedelta(hours=24)
        db.commit()
        try:
            _send_verification_email(user, token)
        except email_service.EmailDeliveryError:
            pass
    return {"message": "If the account exists, a verification email has been sent."}

# POST /auth/login: Checks credentials and creates an authenticated session.
@app.post("/auth/login")
def login(user_data: schemas.UserLogin, response: Response, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == user_data.email).first()
    if not user or not auth.verify_password(user_data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    role = user.role or "student"
    access_token, refresh_token = auth.create_tokens(user.id, role)
    user.last_login = datetime.utcnow()
    db.commit()

    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=60*60, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=60*60*24*7, path="/")

    return {"user": {"id": user.id, "first_name": user.first_name, "last_name": user.last_name, "name": f"{user.first_name} {user.last_name}", "email": user.email, "role": user.role, "email_verified": bool(user.email_verified)}, "access_token": access_token, "refresh_token": refresh_token}


# POST /auth/refresh: Issues a new access token from a valid refresh cookie.
@app.post("/auth/refresh")
def refresh_token(refresh_token: str = Cookie(None), db: Session = Depends(get_db)):
    if not refresh_token:
        raise HTTPException(status_code=401, detail="No refresh token")

    payload = auth.decode_token(refresh_token)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    user = db.query(models.User).filter(models.User.id == payload.get("user_id")).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    access_token, new_refresh_token = auth.create_tokens(user.id, user.role or "student")
    return {"access_token": access_token, "refresh_token": new_refresh_token}


# POST /auth/logout: Clears the access and refresh cookies.
@app.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(key="access_token", path="/")
    response.delete_cookie(key="refresh_token", path="/")
    return {"message": "Logged out successfully"}


# POST /auth/forgot-password: Creates a time-limited password reset token.
@app.post("/auth/forgot-password", response_model=schemas.MessageResponse)
def forgot_password(data: schemas.ForgotPassword, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == data.email).first()
    if user:
        token = secrets.token_urlsafe(32)
        user.password_reset_token = token
        user.password_reset_expires = datetime.utcnow() + timedelta(hours=1)
        db.commit()
        try:
            _send_password_reset_email(user, token)
        except email_service.EmailDeliveryError:
            user.password_reset_token = None
            user.password_reset_expires = None
            db.commit()
    return {"message": "If the email exists, a reset link has been sent."}


# POST /auth/reset-password: Validates a reset token and saves a new password.
@app.post("/auth/reset-password", response_model=schemas.MessageResponse)
def reset_password(data: schemas.ResetPassword, db: Session = Depends(get_db)):
    if data.new_password != data.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match")
    user = db.query(models.User).filter(models.User.password_reset_token == data.token).first()
    if not user or not user.password_reset_expires or user.password_reset_expires < datetime.utcnow():
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user.password_hash = auth.hash_password(data.new_password)
    user.password_reset_token = None
    user.password_reset_expires = None
    db.commit()
    return {"message": "Password reset successfully."}


# GET /auth/me: Returns the authenticated user profile.
@app.get("/auth/me", response_model=schemas.UserResponse)
def me(current_user=Depends(get_current_user)):
    return current_user


from pydantic import BaseModel
from datetime import datetime, timedelta


# Generates a short school application reference.
def _gen_ref():
    return "APP-" + _uuid.uuid4().hex[:8].upper()


# ---------- Phase 3: School Registration Wizard ----------

# POST /applications: Creates application.
@app.post("/applications", response_model=schemas.ApplicationResponse)
def create_application(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if current_user.role and current_user.role != "school":
        raise HTTPException(status_code=403, detail="Only school administrator accounts can start a school application")
    if not current_user.email_verified:
        raise HTTPException(status_code=403, detail="Verify your email address before starting a school application")
    school = models.School(name="Draft School", school_type="secondary", ownership_type="private", status="pending")
    db.add(school)
    db.commit()
    db.refresh(school)

    app_rec = models.SchoolApplication(
        school_id=school.id,
        applicant_user_id=current_user.id,
        application_reference=_gen_ref(),
        status="draft",
    )
    db.add(app_rec)
    db.commit()
    db.refresh(app_rec)
    return {"id": app_rec.id, "application_reference": app_rec.application_reference, "status": app_rec.status, "school_id": school.id}


# GET /applications/{app_id}: Returns application.
@app.get("/applications/{app_id}")
def get_application(app_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    app_rec = db.query(models.SchoolApplication).filter(
        models.SchoolApplication.id == app_id,
        models.SchoolApplication.applicant_user_id == current_user.id
    ).first()
    if not app_rec:
        raise HTTPException(status_code=404, detail="Application not found")
    school = db.query(models.School).filter(models.School.id == app_rec.school_id).first()
    location = db.query(models.SchoolLocation).filter(
        models.SchoolLocation.school_id == app_rec.school_id
    ).first()
    form_data = {}
    if school:
        is_draft = school.name == "Draft School"
        form_data.update({
            "name": "" if is_draft else school.name,
            "school_type": "" if is_draft else school.school_type,
            "ownership_type": "" if is_draft else school.ownership_type,
            "registration_number": school.registration_number or "",
            "school_email": school.school_email or "",
            "school_phone": school.school_phone or "",
            "website": school.website or "",
        })
    if location:
        form_data.update({
            "country": location.country,
            "state": location.state,
            "lga": location.lga,
            "city": location.city,
            "address": location.address or "",
        })
    form_data.update({
        "position": app_rec.applicant_position or "",
        "relationship": app_rec.relationship_to_school or "",
    })
    return {
        "id": app_rec.id,
        "application_reference": app_rec.application_reference,
        "status": app_rec.status,
        "school_id": app_rec.school_id,
        "form_data": form_data,
        "documents": [{"id": d.id, "name": d.file_name, "document_type": d.document_type, "size": d.file_size, "url": f"/applications/{app_rec.id}/documents/{d.id}"} for d in app_rec.documents],
    }


# PUT /applications/{app_id}: Updates application.
@app.put("/applications/{app_id}")
def update_application(app_id: str, payload: schemas.ApplicationUpdate, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec or app_rec.applicant_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Application not found")
    school = db.query(models.School).filter(models.School.id == app_rec.school_id).first()
    if app_rec.status not in ("draft", "changes_requested"):
        raise HTTPException(status_code=400, detail="This application can no longer be changed")
    data = payload.data or {}

    if payload.step == 1:
        if not all(str(data.get(field, "")).strip() for field in ("name", "school_type", "ownership_type")):
            raise HTTPException(status_code=400, detail="School name, type, and ownership are required")
        for k in ("name", "school_type", "ownership_type", "registration_number", "school_email", "school_phone", "website", "logo_url"):
            if k in data and hasattr(school, k):
                setattr(school, k, data[k])
    elif payload.step == 2:
        if not all(str(data.get(field, "")).strip() for field in ("country", "state", "lga", "city")):
            raise HTTPException(status_code=400, detail="Country, state, district, and city are required")
        loc = db.query(models.SchoolLocation).filter(models.SchoolLocation.school_id == school.id).first()
        if not loc:
            loc = models.SchoolLocation(school_id=school.id, country=data.get("country", ""), state=data.get("state", ""), lga=data.get("lga", ""), city=data.get("city", ""), address=data.get("address"))
            db.add(loc)
        else:
            for k in ("country", "state", "lga", "city", "address"):
                if k in data:
                    setattr(loc, k, data[k])
    elif payload.step == 4:
        if not all(str(data.get(field, "")).strip() for field in ("position", "relationship")):
            raise HTTPException(status_code=400, detail="Your position and relationship to the school are required")
        app_rec.applicant_position = data.get("position", app_rec.applicant_position)
        app_rec.relationship_to_school = data.get("relationship", app_rec.relationship_to_school)

    db.commit()
    return {"message": "Saved", "step": payload.step}


# POST /applications/{app_id}/documents: Validates and stores a private school application file.
@app.post("/applications/{app_id}/documents", status_code=201)
async def upload_document(app_id: str, file: UploadFile = File(...), document_type: str = Form("other"), current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id, models.SchoolApplication.applicant_user_id == current_user.id).first()
    if not app_rec:
        raise HTTPException(status_code=404, detail="Application not found")
    if app_rec.status not in ("draft", "changes_requested"):
        raise HTTPException(status_code=409, detail="Documents can only be changed on a draft or returned application")
    if document_type not in {"school_registration", "proof_of_ownership", "other"}:
        raise HTTPException(status_code=422, detail="Choose a supported document type")
    contents = await file.read(APPLICATION_DOCUMENT_MAX_BYTES + 1)
    if not contents:
        raise HTTPException(status_code=400, detail="Choose a file to upload")
    if len(contents) > APPLICATION_DOCUMENT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Documents must be 10 MB or smaller")
    if contents.startswith(b"%PDF-"):
        extension = ".pdf"
    elif contents.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = ".png"
    elif contents.startswith(b"\xff\xd8\xff"):
        extension = ".jpg"
    else:
        raise HTTPException(status_code=415, detail="Upload a PDF, PNG, or JPEG document")
    original = (file.filename or "application-document").replace("\\", "/").split("/")[-1]
    filename = "".join(char for char in original if char.isalnum() or char in " ._()-")[:255].strip() or "application-document"
    storage_key = _uuid.uuid4().hex + extension
    APPLICATION_DOCUMENT_DIR.mkdir(parents=True, exist_ok=True)
    stored_path = _application_document_path(storage_key)
    try:
        stored_path.write_bytes(contents)
        doc = models.ApplicationDocument(application_id=app_rec.id, document_type=document_type, file_name=filename, file_url=storage_key, file_size=len(contents))
        db.add(doc)
        db.commit()
        db.refresh(doc)
    except Exception:
        db.rollback()
        stored_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    return {"id": doc.id, "document_type": doc.document_type, "name": doc.file_name, "size": doc.file_size}

# Downloads an application document for its applicant or an authorized platform reviewer.
@app.get("/applications/{app_id}/documents/{document_id}")
def download_application_document(app_id: str, document_id: str, current_user=Depends(get_current_user), db: Session=Depends(get_db)):
    application = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")
    if application.applicant_user_id != current_user.id and not _is_platform_admin(current_user, db):
        raise HTTPException(status_code=404, detail="Application document not found")
    doc = db.query(models.ApplicationDocument).filter(models.ApplicationDocument.id == document_id, models.ApplicationDocument.application_id == app_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Application document not found")
    path = _application_document_path(doc.file_url)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Application document not found")
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}.get(path.suffix, "application/octet-stream")
    return FileResponse(path, media_type=mime, filename=doc.file_name, headers={"X-Content-Type-Options": "nosniff"})


# Removes an application document while its owner can still edit the application.
@app.delete("/applications/{app_id}/documents/{document_id}")
def delete_application_document(app_id: str, document_id: str, current_user=Depends(get_current_user), db: Session=Depends(get_db)):
    application = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id, models.SchoolApplication.applicant_user_id == current_user.id).first()
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")
    if application.status not in ("draft", "changes_requested"):
        raise HTTPException(status_code=409, detail="Documents can only be changed on a draft or returned application")
    doc = db.query(models.ApplicationDocument).filter(models.ApplicationDocument.id == document_id, models.ApplicationDocument.application_id == app_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Application document not found")
    path = _application_document_path(doc.file_url)
    db.delete(doc)
    db.commit()
    path.unlink(missing_ok=True)
    return {"id": document_id, "deleted": True}

# POST /applications/{app_id}/submit: Submits application.
@app.post("/applications/{app_id}/submit", response_model=schemas.ApplicationResponse)
def submit_application(app_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec or app_rec.applicant_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Application not found")
    if app_rec.status not in ("draft", "changes_requested"):
        raise HTTPException(status_code=400, detail="Application already submitted")
    if not current_user.email_verified:
        raise HTTPException(status_code=403, detail="Verify your email address before submitting a school application")
    school = db.query(models.School).filter(models.School.id == app_rec.school_id).first()
    location = db.query(models.SchoolLocation).filter(models.SchoolLocation.school_id == app_rec.school_id).first()
    if not school or not school.name or school.name == "Draft School" or not school.school_type or not school.ownership_type:
        raise HTTPException(status_code=400, detail="Complete the school information step before submitting")
    if not location or not all((location.country, location.state, location.lga, location.city)):
        raise HTTPException(status_code=400, detail="Complete the school location step before submitting")
    if not app_rec.applicant_position or not app_rec.relationship_to_school:
        raise HTTPException(status_code=400, detail="Complete the applicant information step before submitting")
    app_rec.status = "pending_review"
    app_rec.submitted_at = datetime.utcnow()
    db.commit()
    db.refresh(app_rec)
    return {"id": app_rec.id, "application_reference": app_rec.application_reference, "status": app_rec.status, "school_id": app_rec.school_id}


# ---------- Phase 8, 9, 10: Onboarding, Academic Config, Staff/Students ----------

# Requires an active admin membership in the requested school.
def _school_admin_membership(current_user, db: Session, school_id: Optional[str] = None):
    membership = db.query(models.SchoolMembership).filter(
        models.SchoolMembership.user_id == current_user.id,
        models.SchoolMembership.is_active == True,
    ).first()
    if not membership or not membership.school or not membership.role or membership.role.name != "school_admin":
        raise HTTPException(status_code=403, detail="Active school administrator membership required")
    if school_id and membership.school_id != school_id:
        raise HTTPException(status_code=403, detail="You cannot modify another school's setup")
    if membership.school.status != "approved":
        raise HTTPException(status_code=403, detail="School must be approved before setup")
    return membership


# Serializes a student enrollment application for the dashboard.
def _student_application_response(application):
    return {
        "id": application.id,
        "first_name": application.first_name,
        "last_name": application.last_name,
        "email": application.email,
        "phone": application.phone,
        "date_of_birth": application.date_of_birth,
        "note": application.note,
        "status": application.status,
        "submitted_at": application.submitted_at,
        "requested_class": (
            {"id": application.requested_class.id, "name": application.requested_class.name}
            if application.requested_class else None
        ),
    }


# Validates and creates a pending student enrollment application.
def _new_student_application(payload, school, db: Session):
    email = str(payload.email).strip().lower()
    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()
    if not first_name or not last_name:
        raise HTTPException(status_code=422, detail="Student names cannot be blank")
    if payload.date_of_birth and payload.date_of_birth > datetime.utcnow().date():
        raise HTTPException(status_code=422, detail="Date of birth cannot be in the future")
    existing_user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    existing_enrollment = db.query(models.StudentEnrollment).filter(
        func.lower(models.StudentEnrollment.email) == email
    ).first()
    if existing_user or existing_enrollment:
        raise HTTPException(status_code=409, detail="An account or enrollment already uses this email")

    requested_class_id = payload.requested_class_id
    if requested_class_id:
        requested_class = db.query(models.Class).filter(
            models.Class.id == requested_class_id,
            models.Class.school_id == school.id,
        ).first()
        if not requested_class:
            raise HTTPException(status_code=400, detail="Choose a class belonging to this school")

    application = models.StudentEnrollment(
        school_id=school.id,
        first_name=first_name,
        last_name=last_name,
        email=email,
        phone=payload.phone.strip() if payload.phone else None,
        date_of_birth=payload.date_of_birth,
        note=payload.note.strip() if payload.note else None,
        requested_class_id=requested_class_id,
        status="pending",
    )
    db.add(application)
    return application


# Builds an application from the authenticated student's account, not client-supplied identity fields.
def _new_student_self_application(payload, current_user, db: Session):
    if current_user.role != "student":
        raise HTTPException(status_code=403, detail="Student accounts only")
    first_name = (current_user.first_name or "").strip()
    last_name = (current_user.last_name or "").strip()
    email = (current_user.email or "").strip().lower()
    if not email or not first_name or not last_name:
        raise HTTPException(status_code=400, detail="Complete your account details before applying")

    school = db.query(models.School).filter(
        models.School.id == payload.school_id,
        models.School.status == "approved",
    ).first()
    if not school:
        raise HTTPException(status_code=404, detail="Approved school not found")

    if payload.date_of_birth and payload.date_of_birth > datetime.utcnow().date():
        raise HTTPException(status_code=422, detail="Date of birth cannot be in the future")

    if payload.requested_class_id:
        requested_class = db.query(models.Class).filter(
            models.Class.id == payload.requested_class_id,
            models.Class.school_id == school.id,
        ).first()
        if not requested_class:
            raise HTTPException(status_code=400, detail="Choose a class belonging to this school")

    current_membership = db.query(models.SchoolMembership).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).filter(
        models.SchoolMembership.user_id == current_user.id,
        models.SchoolMembership.school_id == school.id,
        models.SchoolMembership.is_active == True,
        models.Role.name == "student",
        models.Role.school_id == school.id,
    ).first()
    if current_membership:
        raise HTTPException(status_code=409, detail="You are already enrolled at this school")

    application = db.query(models.StudentEnrollment).filter(
        models.StudentEnrollment.user_id == current_user.id,
    ).with_for_update().first()
    if application and application.status in ("pending", "approved"):
        raise HTTPException(status_code=409, detail="You already have an active enrollment application")
    if not application:
        email_application = db.query(models.StudentEnrollment).filter(
            func.lower(models.StudentEnrollment.email) == email,
        ).first()
        if email_application:
            raise HTTPException(status_code=409, detail="An enrollment application already uses your email")

    if application:
        application.school_id = school.id
        application.first_name = first_name
        application.last_name = last_name
        application.email = email
        application.phone = current_user.phone.strip() if current_user.phone else None
        application.date_of_birth = payload.date_of_birth
        application.note = payload.note.strip() if payload.note else None
        application.requested_class_id = payload.requested_class_id
        application.assigned_class_id = None
        application.status = "pending"
        application.submitted_at = datetime.utcnow()
        application.reviewed_at = None
    else:
        application = models.StudentEnrollment(
            school_id=school.id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=current_user.phone.strip() if current_user.phone else None,
            date_of_birth=payload.date_of_birth,
            note=payload.note.strip() if payload.note else None,
            requested_class_id=payload.requested_class_id,
            user_id=current_user.id,
            status="pending",
        )
        db.add(application)
    return application, school


# GET /students/classes: Lists classes in the admin school for enrollment assignment.
@app.get("/students/classes")
def list_student_classes(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    classes = db.query(models.Class).filter(
         models.Class.school_id == school.id
    ).order_by(models.Class.name).all()
    return [{"id": item.id, "name": item.name} for item in classes]


# Lists approved classes assigned to the authenticated student.
def _registered_student_classes(current_user, db: Session):
    if current_user.role != "student":
        raise HTTPException(status_code=403, detail="Student accounts only")
    return db.query(models.Class).join(
        models.StudentEnrollment,
        models.StudentEnrollment.assigned_class_id == models.Class.id,
    ).join(
        models.SchoolMembership,
        and_(
            models.SchoolMembership.user_id == current_user.id,
            models.SchoolMembership.school_id == models.Class.school_id,
            models.SchoolMembership.is_active == True,
        ),
    ).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).filter(
        models.StudentEnrollment.user_id == current_user.id,
        models.StudentEnrollment.school_id == models.Class.school_id,
        models.StudentEnrollment.status == "approved",
        models.Role.name == "student",
        models.Role.school_id == models.Class.school_id,
    ).distinct().order_by(models.Class.name).all()


# Checks the student access to a class subject.
def _student_class_subject(current_user, class_id, subject_id, db: Session):
    school_class = next(
        (item for item in _registered_student_classes(current_user, db) if item.id == class_id),
        None,
    )
    if not school_class:
        raise HTTPException(status_code=404, detail="Class not found for this student")
    subject = db.query(models.Subject).join(
        models.ClassSubject, models.ClassSubject.subject_id == models.Subject.id,
    ).filter(
        models.ClassSubject.class_id == school_class.id,
        models.Subject.id == subject_id,
        models.Subject.school_id == school_class.school_id,
    ).first()
    if not subject:
        raise HTTPException(status_code=404, detail="Subject not found for this class")
    return school_class, subject


# Serializes a class material for an authorized viewer.
def _class_material_response(material):
    return {
        "id": material.id,
        "school_id": material.school_id,
        "class_id": material.class_id,
        "class_name": material.school_class.name if material.school_class else "",
        "subject_id": material.subject_id,
        "subject_name": material.subject.name if material.subject else "",
        "kind": material.kind,
        "title": material.title,
        "topic": material.topic or "General",
        "content": material.content,
        "file_name": material.file_name,
        "has_file": bool(material.storage_key or material.file_path),
        "due_at": material.due_at,
        "created_at": material.created_at,
        "updated_at": material.updated_at,
    }


# GET /students/me/classes: Lists the current user's classes.
@app.get("/students/me/classes")
def list_my_classes(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    classes = _registered_student_classes(current_user, db)
    return [{
        "id": school_class.id,
        "name": school_class.name,
        "school_id": school_class.school_id,
        "subjects": [{
            "id": link.subject.id,
            "name": link.subject.name,
            "code": link.subject.code,
        } for link in school_class.subjects if link.subject],
    } for school_class in classes]


# GET /students/me/classes/{class_id}/subjects/{subject_id}/materials: Lists the current user's subject materials.
@app.get("/students/me/classes/{class_id}/subjects/{subject_id}/materials")
def list_my_subject_materials(
    class_id: str,
    subject_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school_class, subject = _student_class_subject(current_user, class_id, subject_id, db)
    materials = db.query(models.ClassMaterial).filter(
        models.ClassMaterial.class_id == class_id,
        models.ClassMaterial.subject_id == subject_id,
    ).order_by(models.ClassMaterial.created_at.desc()).all()
    return {
        "class": {"id": school_class.id, "name": school_class.name},
        "subject": {"id": subject.id, "name": subject.name, "code": subject.code},
        "notes": [_class_material_response(item) for item in materials if item.kind == "note"],
        "homework": [_class_material_response(item) for item in materials if item.kind == "homework"],
    }


# GET /students/me/grades: Lists the current user's student grades.
@app.get("/students/me/grades")
def list_my_student_grades(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Return only assessment results for the authenticated student's active school memberships."""
    if current_user.role != "student":
        raise HTTPException(status_code=403, detail="Student accounts only")

    rows = db.query(
        models.StudentAssessmentResult,
        models.Assessment,
        models.Subject.name,
        models.Class.name,
        models.AcademicSession.name,
        models.AcademicTerm.name,
    ).join(
        models.Assessment,
        models.Assessment.id == models.StudentAssessmentResult.assessment_id,
    ).join(
        models.Subject, models.Subject.id == models.Assessment.subject_id,
    ).join(
        models.Class, models.Class.id == models.Assessment.class_id,
    ).join(
        models.SchoolMembership,
        and_(
            models.SchoolMembership.user_id == models.StudentAssessmentResult.student_id,
            models.SchoolMembership.school_id == models.Assessment.school_id,
            models.SchoolMembership.is_active == True,
        ),
    ).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).outerjoin(
        models.AcademicSession,
        models.AcademicSession.id == models.Assessment.session_id,
    ).outerjoin(
        models.AcademicTerm,
        models.AcademicTerm.id == models.Assessment.term_id,
    ).filter(
        models.StudentAssessmentResult.student_id == current_user.id,
        models.Role.name == "student",
        models.Role.school_id == models.Assessment.school_id,
    ).order_by(models.StudentAssessmentResult.graded_at.desc()).all()

    results = [{
        "assessment_id": result.id,
        "title": assessment.title,
        "topic": assessment.topic or "General",
        "assessment_type": "Assessment",
        "subject": subject_name,
        "class_name": class_name,
        "session": session_name,
        "term": term_name,
        "score": result.score,
        "max_score": assessment.max_score,
        "graded_at": result.graded_at,
        "comment": result.comment,
    } for result, assessment, subject_name, class_name, session_name, term_name in rows]

    total_score = sum(item["score"] for item in results)
    total_possible = sum(item["max_score"] for item in results)
    return {
        "results": results,
        "summary": {
            "average_percent": round(total_score / total_possible * 100, 1) if total_possible else None,
            "assessment_count": len(results),
            "subject_count": len({item["subject"] for item in results}),
        },
    }


# GET /students/pending: Lists pending students.
@app.get("/students/pending")
def list_pending_students(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    applications = db.query(models.StudentEnrollment).filter(
        models.StudentEnrollment.school_id == school.id,
        models.StudentEnrollment.status == "pending",
    ).order_by(models.StudentEnrollment.submitted_at.desc()).all()
    return [_student_application_response(application) for application in applications]


# GET /students/registered: Lists registered students.
@app.get("/students/registered")
def list_registered_students(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    rows = db.query(models.StudentEnrollment, models.User, models.Class).join(
        models.User, models.StudentEnrollment.user_id == models.User.id
    ).join(
        models.Class, models.StudentEnrollment.assigned_class_id == models.Class.id
    ).join(
        models.SchoolMembership,
        and_(
            models.SchoolMembership.user_id == models.User.id,
            models.SchoolMembership.school_id == school.id,
            models.SchoolMembership.is_active == True,
        ),
    ).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id
    ).filter(
        models.StudentEnrollment.school_id == school.id,
        models.StudentEnrollment.status == "approved",
        models.Role.name == "student",
        models.Role.school_id == school.id,
    ).order_by(models.Class.name, models.User.last_name, models.User.first_name).all()
    return [{
        "id": enrollment.id,
        "user_id": user.id,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "phone": user.phone,
        "class_id": school_class.id,
        "class_name": school_class.name,
        "registered_at": enrollment.reviewed_at,
    } for enrollment, user, school_class in rows]


# GET /students/me/applications: Lists enrollment applications owned by the signed-in student.
@app.get("/students/me/applications")
def list_my_student_applications(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if current_user.role != "student":
        raise HTTPException(status_code=403, detail="Student accounts only")
    applications = db.query(models.StudentEnrollment).filter(
        models.StudentEnrollment.user_id == current_user.id,
    ).order_by(models.StudentEnrollment.submitted_at.desc()).all()
    return [{
        "id": application.id,
        "school_id": application.school_id,
        "school_name": application.school.name if application.school else "School",
        "status": application.status,
        "submitted_at": application.submitted_at,
        "date_of_birth": application.date_of_birth,
        "note": application.note,
        "requested_class": (
            {"id": application.requested_class.id, "name": application.requested_class.name}
            if application.requested_class else None
        ),
    } for application in applications]


# POST /students/me/applications: Submits an enrollment application for the signed-in student.
@app.post("/students/me/applications", status_code=201)
def create_my_student_application(
    payload: schemas.StudentSelfApplicationCreate,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    application, school = _new_student_self_application(payload, current_user, db)
    try:
        db.commit()
        db.refresh(application)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="You already have an enrollment application")
    return {
        "id": application.id,
        "school_id": school.id,
        "school_name": school.name,
        "status": application.status,
        "submitted_at": application.submitted_at,
    }


# POST /students/me/applications/{application_id}/cancel: Cancels only the student's own pending application.
@app.post("/students/me/applications/{application_id}/cancel")
def cancel_my_student_application(
    application_id: str,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    if current_user.role != "student":
        raise HTTPException(status_code=403, detail="Student accounts only")
    application = db.query(models.StudentEnrollment).filter(
        models.StudentEnrollment.id == application_id,
        models.StudentEnrollment.user_id == current_user.id,
    ).with_for_update().first()
    if not application:
        raise HTTPException(status_code=404, detail="Enrollment application not found")
    if application.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending applications can be cancelled")
    application.status = "cancelled"
    db.commit()
    return {"id": application.id, "status": application.status}


# POST /students/applications: Records a pending student enrollment application for the admin school.
@app.post("/students/applications", status_code=201)
def create_student_application(
    payload: schemas.StudentApplicationCreate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    application = _new_student_application(payload, school, db)
    try:
        db.commit()
        db.refresh(application)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account or enrollment already uses this email")
    except Exception:
        db.rollback()
        raise
    return _student_application_response(application)


# POST /students/applications/{application_id}/approve: Approves a pending application, assigns a class, and creates student access.
@app.post("/students/applications/{application_id}/approve")
def approve_student_application(
    application_id: str,
    payload: schemas.StudentEnrollmentApproval,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    application = db.query(models.StudentEnrollment).filter(
        models.StudentEnrollment.id == application_id,
        models.StudentEnrollment.school_id == school.id,
    ).with_for_update().first()
    if not application:
        raise HTTPException(status_code=404, detail="Enrollment application not found")
    if application.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending applications can be approved")
    assigned_class = db.query(models.Class).filter(
        models.Class.id == payload.class_id,
        models.Class.school_id == school.id,
    ).first()
    if not assigned_class:
        raise HTTPException(status_code=400, detail="Choose a class belonging to this school")
    existing_user = db.query(models.User).filter(
        func.lower(models.User.email) == application.email.lower(),
    ).first()
    student_user = None
    activation_token = None
    activation_expires_at = None

    if application.user_id:
        student_user = db.query(models.User).filter(
            models.User.id == application.user_id,
            models.User.role == "student",
        ).first()
        if not student_user or student_user.email.lower() != application.email.lower():
            raise HTTPException(status_code=409, detail="The applicant account could not be verified")
        if existing_user and existing_user.id != student_user.id:
            raise HTTPException(status_code=409, detail="Another account already uses this email")
    elif existing_user:
        raise HTTPException(status_code=409, detail="An account already uses this email")

    if db.query(models.StudentEnrollment).filter(
        func.lower(models.StudentEnrollment.email) == application.email.lower(),
        models.StudentEnrollment.id != application.id,
        models.StudentEnrollment.status.in_(("pending", "approved")),
    ).first():
        raise HTTPException(status_code=409, detail="Another active enrollment uses this email")

    if student_user is None:
        activation_token = secrets.token_urlsafe(32)
        activation_expires_at = datetime.utcnow() + timedelta(hours=24)
        student_user = models.User(
            first_name=application.first_name,
            last_name=application.last_name,
            email=application.email,
            phone=application.phone,
            role="student",
            password_hash=auth.hash_password(secrets.token_urlsafe(48)),
            email_verified=False,
            password_reset_token=activation_token,
            password_reset_expires=activation_expires_at,
        )

    try:
        role = db.query(models.Role).filter(
            models.Role.name == "student",
            models.Role.school_id == school.id,
        ).first()
        if not role:
            role = models.Role(name="student", school_id=school.id)
            db.add(role)
            db.flush()
        if student_user.id is None:
            db.add(student_user)
            db.flush()

        membership = db.query(models.SchoolMembership).filter(
            models.SchoolMembership.user_id == student_user.id,
            models.SchoolMembership.school_id == school.id,
        ).with_for_update().first()
        if membership and membership.is_active:
            raise HTTPException(status_code=409, detail="This student is already an active member of the school")
        if membership:
            membership.role_id = role.id
            membership.is_active = True
            membership.joined_at = membership.joined_at or datetime.utcnow()
        else:
            db.add(models.SchoolMembership(
                user_id=student_user.id,
                school_id=school.id,
                role_id=role.id,
                is_active=True,
                joined_at=datetime.utcnow(),
            ))
        application.status = "approved"
        application.assigned_class_id = assigned_class.id
        application.user_id = student_user.id
        application.reviewed_at = datetime.utcnow()
        db.commit()
        db.refresh(student_user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The enrollment could not be approved")
    except HTTPException:
        db.rollback()
        raise
    return {
        "id": application.id,
        "status": application.status,
        "class_id": assigned_class.id,
        "class_name": assigned_class.name,
        "user_id": student_user.id,
        "account_linked": activation_token is None,
        "activation_token": activation_token,
        "activation_expires_at": activation_expires_at,
    }


# POST /students/applications/{application_id}/reject: Rejects a pending student enrollment application.
@app.post("/students/applications/{application_id}/reject")
def reject_student_application(
    application_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    application = db.query(models.StudentEnrollment).filter(
        models.StudentEnrollment.id == application_id,
        models.StudentEnrollment.school_id == school.id,
    ).with_for_update().first()
    if not application:
        raise HTTPException(status_code=404, detail="Enrollment application not found")
    if application.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending applications can be rejected")
    application.status = "rejected"
    application.reviewed_at = datetime.utcnow()
    db.commit()
    return {"id": application.id, "status": application.status}


# Checks which required school setup sections are complete.
def _school_setup_tasks(school, db: Session):
    location = db.query(models.SchoolLocation).filter(
        models.SchoolLocation.school_id == school.id
    ).first()
    required_level_types = _required_school_level_types(school.school_type)
    configured_level_types = {
        level_type
        for (level_type,) in db.query(models.EducationalLevel.level_type).filter(
            models.EducationalLevel.school_id == school.id,
            models.EducationalLevel.level_type.isnot(None),
        ).distinct().all()
    }
    return {
        "profile": bool(
            school.name
            and school.school_type
            and school.ownership_type
            and location
            and location.country
            and location.state
            and location.lga
            and location.city
        ),
        "sessions": db.query(models.AcademicSession).filter(models.AcademicSession.school_id == school.id).count() > 0,
        "terms": db.query(models.AcademicTerm).filter(models.AcademicTerm.school_id == school.id).count() > 0,
        "levels": bool(required_level_types) and set(required_level_types).issubset(configured_level_types),
        "classes": db.query(models.Class).filter(models.Class.school_id == school.id).count() > 0,
        "subjects": db.query(models.Subject).filter(models.Subject.school_id == school.id).count() > 0,
    }


# Maps a school type to its required level categories.
def _required_school_level_types(school_type: str):
    if school_type == "primary":
        return ("primary",)
    if school_type == "secondary":
        return ("secondary",)
    if school_type == "both":
        return ("primary", "secondary")
    return ()


# Builds the school setup requirements shown in the dashboard.
def _school_setup_requirements(school):
    required_level_types = _required_school_level_types(school.school_type)
    return {
        "school_type": school.school_type,
        "required_level_types": list(required_level_types),
        "level_setup_label": {
            "primary": "Primary setup",
            "secondary": "Secondary setup",
            "both": "Primary + secondary setup",
        }.get(school.school_type, "School setup"),
    }


# Recalculates and stores school setup progress.
def _update_school_setup_status(school, db: Session):
    tasks = _school_setup_tasks(school, db)
    progress = round(sum(1 for complete in tasks.values() if complete) / len(tasks) * 100)
    settings = db.query(models.SchoolSetting).filter(models.SchoolSetting.school_id == school.id).first()
    if not settings:
        settings = models.SchoolSetting(school_id=school.id, onboarding_progress=progress)
        db.add(settings)
    else:
        settings.onboarding_progress = progress
    school.is_operational = school.status == "approved" and all(tasks.values())
    return tasks, progress


# GET /onboarding/checklist: Returns the school setup checklist and completion status.
@app.get("/onboarding/checklist")
def onboarding_checklist(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    membership = _school_admin_membership(current_user, db)
    school = membership.school
    tasks, progress = _update_school_setup_status(school, db)
    db.commit()
    return {
        "tasks": tasks,
        "progress": progress,
        "operational": school.is_operational,
        "requirements": _school_setup_requirements(school),
    }


# GET /schools/directory: Lists approved schools and their public location and school type.
@app.get("/schools/directory")
def list_school_directory(db: Session = Depends(get_db)):
    rows = db.query(models.School, models.SchoolLocation).outerjoin(
        models.SchoolLocation,
        models.SchoolLocation.school_id == models.School.id,
    ).filter(
        models.School.status == "approved",
    ).order_by(
        func.lower(models.School.name),
        models.School.id,
    ).all()
    directory = []
    for school, location in rows:
        location_parts = [
            location.city if location else None,
            location.state if location else None,
            location.country if location else None,
        ]
        classes = db.query(models.Class).filter(
            models.Class.school_id == school.id,
        ).order_by(models.Class.name).all()
        directory.append({
            "id": school.id,
            "name": school.name,
            "location": ", ".join(part.strip() for part in location_parts if part and part.strip()),
            "school_type": school.school_type,
            "classes": [{"id": item.id, "name": item.name} for item in classes],
        })
    return directory

# GET /schools/me: Returns the authenticated school profile and setup data.
@app.get("/schools/me")
def current_school(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    membership = _school_admin_membership(current_user, db)
    school = membership.school
    location = db.query(models.SchoolLocation).filter(
        models.SchoolLocation.school_id == school.id
    ).first()
    application = db.query(models.SchoolApplication).filter(
        models.SchoolApplication.school_id == school.id,
        models.SchoolApplication.applicant_user_id == current_user.id,
    ).order_by(models.SchoolApplication.created_at.desc()).first()
    tasks, progress = _update_school_setup_status(school, db)
    db.commit()

    sessions = db.query(models.AcademicSession).filter(
        models.AcademicSession.school_id == school.id
    ).order_by(models.AcademicSession.created_at).all()
    terms = db.query(models.AcademicTerm).filter(
        models.AcademicTerm.school_id == school.id
    ).order_by(models.AcademicTerm.created_at).all()
    levels = db.query(models.EducationalLevel).filter(
        models.EducationalLevel.school_id == school.id
    ).order_by(models.EducationalLevel.order_index, models.EducationalLevel.created_at).all()
    classes = db.query(models.Class).filter(
        models.Class.school_id == school.id
    ).order_by(models.Class.created_at).all()
    subjects = db.query(models.Subject).filter(
        models.Subject.school_id == school.id
    ).order_by(models.Subject.created_at).all()
    return {
        "school": {
            "id": school.id,
            "name": school.name,
            "school_type": school.school_type,
            "ownership_type": school.ownership_type,
            "registration_number": school.registration_number,
            "school_email": school.school_email,
            "school_phone": school.school_phone,
            "website": school.website,
            "status": school.status,
            "subscription_status": school.subscription_status,
        },
        "location": {
            "country": location.country,
            "state": location.state,
            "lga": location.lga,
            "city": location.city,
            "address": location.address,
        } if location else None,
        "application": {
            "reference": application.application_reference,
            "status": application.status,
        } if application else None,
        "checklist": {
            "tasks": tasks,
            "progress": progress,
            "operational": school.is_operational,
            "requirements": _school_setup_requirements(school),
        },
        "setup": {
            "sessions": [{"id": item.id, "name": item.name, "is_current": item.is_current} for item in sessions],
            "terms": [{
                "id": item.id,
                "name": item.name,
                "session_id": item.session_id,
                "is_current": item.is_current,
            } for item in terms],
            "levels": [{"id": item.id, "name": item.name, "level_type": item.level_type} for item in levels],
            "classes": [{"id": item.id, "name": item.name, "level_id": item.level_id} for item in classes],
            "subjects": [{
                "id": item.id,
                "name": item.name,
                "code": item.code,
                "class_ids": [link.class_id for link in item.class_links],
            } for item in subjects],
        },
    }


# PUT /schools/me/profile: Updates school profile.
@app.put("/schools/me/profile")
def update_school_profile(
    payload: schemas.SchoolProfileUpdate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership = _school_admin_membership(current_user, db)
    school = membership.school
    for field in ("name", "school_type", "ownership_type", "registration_number", "school_email", "school_phone", "website"):
        value = getattr(payload, field)
        setattr(school, field, str(value) if field == "school_email" and value else value)

    location = db.query(models.SchoolLocation).filter(
        models.SchoolLocation.school_id == school.id
    ).first()
    if not location:
        location = models.SchoolLocation(school_id=school.id)
        db.add(location)
    for field in ("country", "state", "lga", "city", "address"):
        setattr(location, field, getattr(payload, field))

    tasks, progress = _update_school_setup_status(school, db)
    db.commit()
    return {"message": "School profile saved", "tasks": tasks, "progress": progress, "operational": school.is_operational}


# POST /schools/me/setup/{section}: Creates school setup item.
@app.post("/schools/me/setup/{section}")
def create_school_setup_item(
    section: str,
    payload: schemas.SchoolSetupItemCreate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership = _school_admin_membership(current_user, db)
    school = membership.school
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name cannot be blank")
    if section == "session":
        exists = db.query(models.AcademicSession).filter(
            models.AcademicSession.school_id == school.id,
            models.AcademicSession.name == name,
        ).first()
        if exists:
            raise HTTPException(status_code=409, detail="That academic session already exists")
        item = models.AcademicSession(school_id=school.id, name=name, is_current=not bool(school.sessions))
    elif section == "term":
        session = db.query(models.AcademicSession).filter(
            models.AcademicSession.id == payload.session_id,
            models.AcademicSession.school_id == school.id,
        ).first()
        if not session:
            raise HTTPException(status_code=400, detail="Choose an academic session belonging to this school")
        exists = db.query(models.AcademicTerm).filter(
            models.AcademicTerm.school_id == school.id,
            models.AcademicTerm.session_id == session.id,
            models.AcademicTerm.name == name,
        ).first()
        if exists:
            raise HTTPException(status_code=409, detail="That term already exists in this session")
        item = models.AcademicTerm(school_id=school.id, session_id=session.id, name=name, is_current=not bool(session.terms))
    elif section == "level":
        allowed_level_types = _required_school_level_types(school.school_type)
        if payload.level_type not in allowed_level_types:
            raise HTTPException(
                status_code=400,
                detail="Choose a level type that matches this school's selected type",
            )
        exists = db.query(models.EducationalLevel).filter(
            models.EducationalLevel.school_id == school.id,
            models.EducationalLevel.name == name,
        ).first()
        if exists:
            raise HTTPException(status_code=409, detail="That educational level already exists")
        item = models.EducationalLevel(
            school_id=school.id,
            name=name,
            level_type=payload.level_type,
            order_index=db.query(models.EducationalLevel).filter(models.EducationalLevel.school_id == school.id).count(),
        )
    elif section == "class":
        level = None
        if payload.level_id:
            level = db.query(models.EducationalLevel).filter(
                models.EducationalLevel.id == payload.level_id,
                models.EducationalLevel.school_id == school.id,
            ).first()
            if not level:
                raise HTTPException(status_code=400, detail="Choose an educational level belonging to this school")
            if level.level_type not in _required_school_level_types(school.school_type):
                raise HTTPException(
                    status_code=400,
                    detail="Choose an educational level that matches this school's selected type",
                )
        exists = db.query(models.Class).filter(
            models.Class.school_id == school.id,
            models.Class.name == name,
        ).first()
        if exists:
            raise HTTPException(status_code=409, detail="That class already exists")
        item = models.Class(school_id=school.id, name=name, level_id=level.id if level else None)
    elif section == "subject":
        exists = db.query(models.Subject).filter(
            models.Subject.school_id == school.id,
            models.Subject.name == name,
        ).first()
        if exists:
            raise HTTPException(status_code=409, detail="That subject already exists")
        item = models.Subject(school_id=school.id, name=name)
    else:
        raise HTTPException(status_code=404, detail="Unknown school setup section")

    db.add(item)
    tasks, progress = _update_school_setup_status(school, db)
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "name": item.name,
        "tasks": tasks,
        "progress": progress,
        "operational": school.is_operational,
    }


# PUT /schools/me/classes/{class_id}: Updates school class.
@app.put("/schools/me/classes/{class_id}")
def update_school_class(
    class_id: str,
    payload: schemas.SchoolClassUpdate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Class name cannot be blank")
    school_class = db.query(models.Class).filter(
        models.Class.id == class_id,
        models.Class.school_id == school.id,
    ).first()
    if not school_class:
        raise HTTPException(status_code=404, detail="Class not found")
    duplicate = db.query(models.Class).filter(
        models.Class.school_id == school.id,
        models.Class.name == name,
        models.Class.id != school_class.id,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="That class already exists")

    level = None
    if payload.level_id:
        level = db.query(models.EducationalLevel).filter(
            models.EducationalLevel.id == payload.level_id,
            models.EducationalLevel.school_id == school.id,
        ).first()
        if not level:
            raise HTTPException(status_code=400, detail="Choose an educational level belonging to this school")
        if level.level_type not in _required_school_level_types(school.school_type):
            raise HTTPException(
                status_code=400,
                detail="Choose an educational level that matches this school's selected type",
            )

    school_class.name = name
    school_class.level_id = level.id if level else None
    _update_school_setup_status(school, db)
    db.commit()
    return {"id": school_class.id, "name": school_class.name, "level_id": school_class.level_id}


# DELETE /schools/me/classes/{class_id}: Deletes school class.
@app.delete("/schools/me/classes/{class_id}")
def delete_school_class(
    class_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    school_class = db.query(models.Class).filter(
        models.Class.id == class_id,
        models.Class.school_id == school.id,
    ).first()
    if not school_class:
        raise HTTPException(status_code=404, detail="Class not found")
    has_enrollments = db.query(models.StudentEnrollment.id).filter(
        models.StudentEnrollment.school_id == school.id,
        (
            (models.StudentEnrollment.requested_class_id == school_class.id)
            | (models.StudentEnrollment.assigned_class_id == school_class.id)
        ),
    ).first()
    if has_enrollments:
        raise HTTPException(
            status_code=409,
            detail="This class has student enrollment records. Reassign or resolve them before deleting the class.",
        )
    has_academic_records = any((
        db.query(models.AttendanceRecord.id).filter(
            models.AttendanceRecord.class_id == school_class.id,
        ).first(),
        db.query(models.Assessment.id).filter(
            models.Assessment.class_id == school_class.id,
        ).first(),
        db.query(models.TimetableEntry.id).filter(
            models.TimetableEntry.class_id == school_class.id,
        ).first(),
    ))
    if has_academic_records:
        raise HTTPException(
            status_code=409,
            detail="This class has attendance, assessment, or timetable records. Resolve them before deleting the class.",
        )
    db.delete(school_class)
    _update_school_setup_status(school, db)
    db.commit()
    return {"message": "Class deleted"}


# Checks that class assignments belong to the same school.
def _validate_school_subject_classes(class_ids, school, db: Session):
    if len(class_ids) != len(set(class_ids)):
        raise HTTPException(status_code=400, detail="Choose each class only once")
    if not class_ids:
        return []
    classes = db.query(models.Class).filter(
        models.Class.school_id == school.id,
        models.Class.id.in_(class_ids),
    ).all()
    if len(classes) != len(class_ids):
        raise HTTPException(status_code=400, detail="Choose classes belonging to this school")
    return classes


# Checks school ownership of a class and subject pair.
def _validate_class_subject_for_school(class_id, subject_id, school, db: Session):
    class_link = db.query(models.ClassSubject).join(
        models.Class, models.Class.id == models.ClassSubject.class_id,
    ).join(
        models.Subject, models.Subject.id == models.ClassSubject.subject_id,
    ).filter(
        models.ClassSubject.class_id == class_id,
        models.ClassSubject.subject_id == subject_id,
        models.Class.school_id == school.id,
        models.Subject.school_id == school.id,
    ).first()
    if not class_link:
        raise HTTPException(status_code=400, detail="Choose a subject assigned to a class in this school")
    return class_link


# GET /schools/me/class-materials: Lists school class materials.
@app.get("/schools/me/class-materials")
def list_school_class_materials(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    materials = db.query(models.ClassMaterial).filter(
        models.ClassMaterial.school_id == school.id,
    ).order_by(models.ClassMaterial.created_at.desc()).all()
    return [_class_material_response(item) for item in materials]


# POST /schools/me/class-materials: Creates school class material.
@app.post("/schools/me/class-materials", status_code=201)
def create_school_class_material(
    payload: schemas.ClassMaterialWrite,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    class_link = _validate_class_subject_for_school(payload.class_id, payload.subject_id, school, db)
    material = models.ClassMaterial(
        school_id=school.id,
        class_id=class_link.class_id,
        subject_id=class_link.subject_id,
        kind=payload.kind,
        title=payload.title.strip(),
        content=payload.content.strip(),
        due_at=payload.due_at,
        created_by=current_user.id,
    )
    if not material.title or not material.content:
        raise HTTPException(status_code=422, detail="Title and content cannot be blank")
    db.add(material)
    db.commit()
    db.refresh(material)
    return _class_material_response(material)


# PUT /schools/me/class-materials/{material_id}: Updates school class material.
@app.put("/schools/me/class-materials/{material_id}")
def update_school_class_material(
    material_id: str,
    payload: schemas.ClassMaterialWrite,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    material = db.query(models.ClassMaterial).filter(
        models.ClassMaterial.id == material_id,
        models.ClassMaterial.school_id == school.id,
    ).first()
    if not material:
        raise HTTPException(status_code=404, detail="Class material not found")
    class_link = _validate_class_subject_for_school(payload.class_id, payload.subject_id, school, db)
    title, content = payload.title.strip(), payload.content.strip()
    if not title or not content:
        raise HTTPException(status_code=422, detail="Title and content cannot be blank")
    material.class_id = class_link.class_id
    material.subject_id = class_link.subject_id
    material.kind = payload.kind
    material.title = title
    material.content = content
    material.due_at = payload.due_at
    db.commit()
    db.refresh(material)
    return _class_material_response(material)


# DELETE /schools/me/class-materials/{material_id}: Deletes school class material.
@app.delete("/schools/me/class-materials/{material_id}")
def delete_school_class_material(
    material_id: str,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    material = db.query(models.ClassMaterial).filter(
        models.ClassMaterial.id == material_id,
        models.ClassMaterial.school_id == school.id,
    ).first()
    if not material:
        raise HTTPException(status_code=404, detail="Class material not found")
    db.delete(material)
    db.commit()
    return {"message": "Class material deleted", "id": material_id}


# POST /schools/me/subjects: Creates school subject.
@app.post("/schools/me/subjects", status_code=201)
def create_school_subject(
    payload: schemas.SchoolSubjectWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Subject name cannot be blank")
    exists = db.query(models.Subject).filter(
        models.Subject.school_id == school.id,
        models.Subject.name == name,
    ).first()
    if exists:
        raise HTTPException(status_code=409, detail="That subject already exists")
    classes = _validate_school_subject_classes(payload.class_ids, school, db)
    code = payload.code.strip() if payload.code else None
    subject = models.Subject(school_id=school.id, name=name, code=code or None)
    db.add(subject)
    db.flush()
    db.add_all([
        models.ClassSubject(class_id=school_class.id, subject_id=subject.id)
        for school_class in classes
    ])
    tasks, progress = _update_school_setup_status(school, db)
    db.commit()
    return {
        "id": subject.id,
        "name": subject.name,
        "code": subject.code,
        "class_ids": [school_class.id for school_class in classes],
        "tasks": tasks,
        "progress": progress,
        "operational": school.is_operational,
    }


# PUT /schools/me/subjects/{subject_id}: Updates school subject.
@app.put("/schools/me/subjects/{subject_id}")
def update_school_subject(
    subject_id: str,
    payload: schemas.SchoolSubjectWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    subject = db.query(models.Subject).filter(
        models.Subject.id == subject_id,
        models.Subject.school_id == school.id,
    ).first()
    if not subject:
        raise HTTPException(status_code=404, detail="Subject not found")
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Subject name cannot be blank")
    duplicate = db.query(models.Subject).filter(
        models.Subject.school_id == school.id,
        models.Subject.name == name,
        models.Subject.id != subject.id,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="That subject already exists")
    classes = _validate_school_subject_classes(payload.class_ids, school, db)
    retained_class_ids = {school_class.id for school_class in classes}
    referenced_class_ids = {
        class_id for (class_id,) in db.query(models.Assessment.class_id).filter(
            models.Assessment.school_id == school.id,
            models.Assessment.subject_id == subject.id,
        ).all()
    }
    referenced_class_ids.update(
        class_id for (class_id,) in db.query(models.TimetableEntry.class_id).filter(
            models.TimetableEntry.school_id == school.id,
            models.TimetableEntry.subject_id == subject.id,
        ).all()
    )
    if not referenced_class_ids.issubset(retained_class_ids):
        raise HTTPException(
            status_code=409,
            detail="This subject has assessment or timetable records for a class. Keep those class assignments or resolve the records first.",
        )

    subject.name = name
    code = payload.code.strip() if payload.code else None
    subject.code = code or None
    db.query(models.ClassSubject).filter(
        models.ClassSubject.subject_id == subject.id
    ).delete(synchronize_session=False)
    db.add_all([
        models.ClassSubject(class_id=school_class.id, subject_id=subject.id)
        for school_class in classes
    ])
    _update_school_setup_status(school, db)
    db.commit()
    return {
        "id": subject.id,
        "name": subject.name,
        "code": subject.code,
        "class_ids": [school_class.id for school_class in classes],
    }


# DELETE /schools/me/subjects/{subject_id}: Deletes school subject.
@app.delete("/schools/me/subjects/{subject_id}")
def delete_school_subject(
    subject_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    subject = db.query(models.Subject).filter(
        models.Subject.id == subject_id,
        models.Subject.school_id == school.id,
    ).first()
    if not subject:
        raise HTTPException(status_code=404, detail="Subject not found")
    has_academic_records = any((
        db.query(models.Assessment.id).filter(
            models.Assessment.subject_id == subject.id,
        ).first(),
        db.query(models.TimetableEntry.id).filter(
            models.TimetableEntry.subject_id == subject.id,
        ).first(),
    ))
    if has_academic_records:
        raise HTTPException(
            status_code=409,
            detail="This subject has assessment or timetable records. Resolve them before deleting the subject.",
        )
    db.delete(subject)
    _update_school_setup_status(school, db)
    db.commit()
    return {"message": "Subject deleted"}


# Sets the current academic session and clears competing selections.
def _set_current_academic_session(session, school, db: Session):
    db.query(models.AcademicSession).filter(
        models.AcademicSession.school_id == school.id,
        models.AcademicSession.id != session.id,
    ).update({models.AcademicSession.is_current: False}, synchronize_session=False)
    session.is_current = True


# Sets the current academic term and clears competing selections.
def _set_current_academic_term(term, db: Session):
    db.query(models.AcademicTerm).filter(
        models.AcademicTerm.school_id == term.school_id,
        models.AcademicTerm.session_id == term.session_id,
        models.AcademicTerm.id != term.id,
    ).update({models.AcademicTerm.is_current: False}, synchronize_session=False)
    term.is_current = True


# POST /schools/me/sessions: Creates school academic session.
@app.post("/schools/me/sessions", status_code=201)
def create_school_academic_session(
    payload: schemas.SchoolAcademicSessionWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Academic session name cannot be blank")
    if db.query(models.AcademicSession).filter(
        models.AcademicSession.school_id == school.id,
        models.AcademicSession.name == name,
    ).first():
        raise HTTPException(status_code=409, detail="That academic session already exists")
    is_current = payload.is_current or not db.query(models.AcademicSession).filter(
        models.AcademicSession.school_id == school.id,
    ).first()
    session = models.AcademicSession(
        school_id=school.id,
        name=name,
        is_current=False,
    )
    db.add(session)
    db.flush()
    if is_current:
        _set_current_academic_session(session, school, db)
    tasks, progress = _update_school_setup_status(school, db)
    db.commit()
    return {
        "id": session.id,
        "name": session.name,
        "is_current": session.is_current,
        "tasks": tasks,
        "progress": progress,
        "operational": school.is_operational,
    }


# PUT /schools/me/sessions/{session_id}: Updates school academic session.
@app.put("/schools/me/sessions/{session_id}")
def update_school_academic_session(
    session_id: str,
    payload: schemas.SchoolAcademicSessionWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    session = db.query(models.AcademicSession).filter(
        models.AcademicSession.id == session_id,
        models.AcademicSession.school_id == school.id,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Academic session not found")
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Academic session name cannot be blank")
    duplicate = db.query(models.AcademicSession).filter(
        models.AcademicSession.school_id == school.id,
        models.AcademicSession.name == name,
        models.AcademicSession.id != session.id,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="That academic session already exists")
    session.name = name
    if payload.is_current:
        _set_current_academic_session(session, school, db)
    else:
        session.is_current = False
    _update_school_setup_status(school, db)
    db.commit()
    return {"id": session.id, "name": session.name, "is_current": session.is_current}


# DELETE /schools/me/sessions/{session_id}: Deletes school academic session.
@app.delete("/schools/me/sessions/{session_id}")
def delete_school_academic_session(
    session_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    session = db.query(models.AcademicSession).filter(
        models.AcademicSession.id == session_id,
        models.AcademicSession.school_id == school.id,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Academic session not found")
    term_ids = [term_id for (term_id,) in db.query(models.AcademicTerm.id).filter(
        models.AcademicTerm.session_id == session.id,
    ).all()]
    if db.query(models.Assessment.id).filter(
        models.Assessment.school_id == school.id,
        (
            (models.Assessment.session_id == session.id)
            | models.Assessment.term_id.in_(term_ids)
        ),
    ).first():
        raise HTTPException(
            status_code=409,
            detail="This academic session has assessment records. Delete those assessments before deleting the session.",
        )
    was_current = session.is_current
    db.delete(session)
    db.flush()
    if was_current:
        replacement = db.query(models.AcademicSession).filter(
            models.AcademicSession.school_id == school.id,
        ).order_by(models.AcademicSession.created_at.desc()).first()
        if replacement:
            replacement.is_current = True
    _update_school_setup_status(school, db)
    db.commit()
    return {"message": "Academic session deleted"}


# POST /schools/me/sessions/{session_id}/terms: Creates school academic term.
@app.post("/schools/me/sessions/{session_id}/terms", status_code=201)
def create_school_academic_term(
    session_id: str,
    payload: schemas.SchoolAcademicTermWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    session = db.query(models.AcademicSession).filter(
        models.AcademicSession.id == session_id,
        models.AcademicSession.school_id == school.id,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Academic session not found")
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Academic term name cannot be blank")
    if db.query(models.AcademicTerm).filter(
        models.AcademicTerm.school_id == school.id,
        models.AcademicTerm.session_id == session.id,
        models.AcademicTerm.name == name,
    ).first():
        raise HTTPException(status_code=409, detail="That term already exists in this session")
    is_current = payload.is_current or not db.query(models.AcademicTerm).filter(
        models.AcademicTerm.school_id == school.id,
        models.AcademicTerm.session_id == session.id,
    ).first()
    term = models.AcademicTerm(
        school_id=school.id,
        session_id=session.id,
        name=name,
        is_current=False,
    )
    db.add(term)
    db.flush()
    if is_current:
        _set_current_academic_term(term, db)
    tasks, progress = _update_school_setup_status(school, db)
    db.commit()
    return {
        "id": term.id,
        "name": term.name,
        "session_id": term.session_id,
        "is_current": term.is_current,
        "tasks": tasks,
        "progress": progress,
        "operational": school.is_operational,
    }


# PUT /schools/me/terms/{term_id}: Updates school academic term.
@app.put("/schools/me/terms/{term_id}")
def update_school_academic_term(
    term_id: str,
    payload: schemas.SchoolAcademicTermWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    term = db.query(models.AcademicTerm).filter(
        models.AcademicTerm.id == term_id,
        models.AcademicTerm.school_id == school.id,
    ).first()
    if not term:
        raise HTTPException(status_code=404, detail="Academic term not found")
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Academic term name cannot be blank")
    duplicate = db.query(models.AcademicTerm).filter(
        models.AcademicTerm.school_id == school.id,
        models.AcademicTerm.session_id == term.session_id,
        models.AcademicTerm.name == name,
        models.AcademicTerm.id != term.id,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="That term already exists in this session")
    term.name = name
    if payload.is_current:
        _set_current_academic_term(term, db)
    else:
        term.is_current = False
    _update_school_setup_status(school, db)
    db.commit()
    return {
        "id": term.id,
        "name": term.name,
        "session_id": term.session_id,
        "is_current": term.is_current,
    }


# DELETE /schools/me/terms/{term_id}: Deletes school academic term.
@app.delete("/schools/me/terms/{term_id}")
def delete_school_academic_term(
    term_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    term = db.query(models.AcademicTerm).filter(
        models.AcademicTerm.id == term_id,
        models.AcademicTerm.school_id == school.id,
    ).first()
    if not term:
        raise HTTPException(status_code=404, detail="Academic term not found")
    if db.query(models.Assessment.id).filter(
        models.Assessment.school_id == school.id,
        models.Assessment.term_id == term.id,
    ).first():
        raise HTTPException(
            status_code=409,
            detail="This academic term has assessment records. Delete those assessments before deleting the term.",
        )
    was_current = term.is_current
    session_id = term.session_id
    db.delete(term)
    db.flush()
    if was_current:
        replacement = db.query(models.AcademicTerm).filter(
            models.AcademicTerm.school_id == school.id,
            models.AcademicTerm.session_id == session_id,
        ).order_by(models.AcademicTerm.created_at.desc()).first()
        if replacement:
            replacement.is_current = True
    _update_school_setup_status(school, db)
    db.commit()
    return {"message": "Academic term deleted"}


# Loads approved students assigned to a class.
def _registered_students_for_class(school_id: str, class_id: str, db: Session):
    return db.query(models.User).join(
        models.StudentEnrollment,
        models.StudentEnrollment.user_id == models.User.id,
    ).join(
        models.SchoolMembership,
        and_(
            models.SchoolMembership.user_id == models.User.id,
            models.SchoolMembership.school_id == school_id,
            models.SchoolMembership.is_active == True,
        ),
    ).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id
    ).filter(
        models.StudentEnrollment.school_id == school_id,
        models.StudentEnrollment.assigned_class_id == class_id,
        models.StudentEnrollment.status == "approved",
        models.Role.name == "student",
        models.Role.school_id == school_id,
    ).order_by(models.User.last_name, models.User.first_name).all()


# GET /schools/me/attendance: Returns school attendance.
@app.get("/schools/me/attendance")
def get_school_attendance(
    class_id: str,
    attendance_date: date,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    school_class = db.query(models.Class).filter(
        models.Class.id == class_id,
        models.Class.school_id == school.id,
    ).first()
    if not school_class:
        raise HTTPException(status_code=404, detail="Class not found")
    students = _registered_students_for_class(school.id, school_class.id, db)
    records = db.query(models.AttendanceRecord).filter(
        models.AttendanceRecord.school_id == school.id,
        models.AttendanceRecord.class_id == school_class.id,
        models.AttendanceRecord.attendance_date == attendance_date,
    ).all()
    records_by_student = {record.student_id: record for record in records}
    return {
        "class_id": school_class.id,
        "class_name": school_class.name,
        "attendance_date": attendance_date,
        "students": [{
            "id": student.id,
            "first_name": student.first_name,
            "last_name": student.last_name,
            "email": student.email,
            "status": records_by_student[student.id].status if student.id in records_by_student else None,
            "note": records_by_student[student.id].note if student.id in records_by_student else None,
        } for student in students],
    }


# PUT /schools/me/attendance: Saves attendance records for classes in the admin school.
@app.put("/schools/me/attendance")
def save_school_attendance(
    payload: schemas.AttendanceBatchWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    school_class = db.query(models.Class).filter(
        models.Class.id == payload.class_id,
        models.Class.school_id == school.id,
    ).first()
    if not school_class:
        raise HTTPException(status_code=404, detail="Class not found")
    student_ids = [record.student_id for record in payload.records]
    if len(student_ids) != len(set(student_ids)):
        raise HTTPException(status_code=400, detail="Each student can appear only once")
    enrolled_ids = {
        student.id for student in _registered_students_for_class(school.id, school_class.id, db)
    }
    if any(student_id not in enrolled_ids for student_id in student_ids):
        raise HTTPException(status_code=400, detail="Attendance can only be recorded for registered students in this class")
    for submitted in payload.records:
        record = db.query(models.AttendanceRecord).filter(
            models.AttendanceRecord.school_id == school.id,
            models.AttendanceRecord.class_id == school_class.id,
            models.AttendanceRecord.student_id == submitted.student_id,
            models.AttendanceRecord.attendance_date == payload.attendance_date,
        ).first()
        if not record:
            record = models.AttendanceRecord(
                school_id=school.id,
                class_id=school_class.id,
                student_id=submitted.student_id,
                attendance_date=payload.attendance_date,
                marked_by=current_user.id,
            )
            db.add(record)
        record.status = submitted.status
        record.note = submitted.note.strip() if submitted.note else None
        record.marked_by = current_user.id
    db.commit()
    return {"message": "Attendance saved", "count": len(payload.records)}


# Checks that assessment references stay within one school.
def _validate_assessment_scope(school, class_id, subject_id, session_id, term_id, db: Session):
    school_class = db.query(models.Class).filter(
        models.Class.id == class_id,
        models.Class.school_id == school.id,
    ).first()
    if not school_class:
        raise HTTPException(status_code=400, detail="Choose a class belonging to this school")
    subject = db.query(models.Subject).filter(
        models.Subject.id == subject_id,
        models.Subject.school_id == school.id,
    ).first()
    if not subject:
        raise HTTPException(status_code=400, detail="Choose a subject belonging to this school")
    if not db.query(models.ClassSubject.id).filter(
        models.ClassSubject.class_id == school_class.id,
        models.ClassSubject.subject_id == subject.id,
    ).first():
        raise HTTPException(status_code=400, detail="Assign this subject to the selected class first")
    session = None
    if session_id:
        session = db.query(models.AcademicSession).filter(
            models.AcademicSession.id == session_id,
            models.AcademicSession.school_id == school.id,
        ).first()
        if not session:
            raise HTTPException(status_code=400, detail="Choose an academic session belonging to this school")
    elif term_id:
        raise HTTPException(status_code=400, detail="Choose a session for the selected term")
    term = None
    if term_id:
        term = db.query(models.AcademicTerm).filter(
            models.AcademicTerm.id == term_id,
            models.AcademicTerm.school_id == school.id,
            models.AcademicTerm.session_id == session.id,
        ).first()
        if not term:
            raise HTTPException(status_code=400, detail="Choose a term belonging to the selected session")
    return school_class, subject, session, term


# GET /schools/me/assessments: Lists school assessments.
@app.get("/schools/me/assessments")
def list_school_assessments(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    assessments = db.query(models.Assessment).filter(
        models.Assessment.school_id == school.id,
    ).order_by(models.Assessment.created_at.desc()).all()
    results_by_assessment = {}
    for assessment_id, student_id, score, comment, first_name, last_name in db.query(
        models.StudentAssessmentResult.assessment_id,
        models.StudentAssessmentResult.student_id,
        models.StudentAssessmentResult.score,
        models.StudentAssessmentResult.comment,
        models.User.first_name,
        models.User.last_name,
    ).join(
        models.User, models.User.id == models.StudentAssessmentResult.student_id
    ).join(
        models.Assessment, models.Assessment.id == models.StudentAssessmentResult.assessment_id
    ).filter(
        models.Assessment.school_id == school.id,
    ).all():
        results_by_assessment.setdefault(assessment_id, []).append({
            "student_id": student_id,
            "first_name": first_name,
            "last_name": last_name,
            "score": score,
            "comment": comment,
        })
    return [{
        "id": assessment.id,
        "title": assessment.title,
        "topic": assessment.topic or "General",
        "class_id": assessment.class_id,
        "class_name": assessment.school_class.name if assessment.school_class else "",
        "subject_id": assessment.subject_id,
        "subject_name": assessment.subject.name if assessment.subject else "",
        "session_id": assessment.session_id,
        "term_id": assessment.term_id,
        "session_name": assessment.session.name if assessment.session else None,
        "term_name": assessment.term.name if assessment.term else None,
        "max_score": assessment.max_score,
        "results": results_by_assessment.get(assessment.id, []),
    } for assessment in assessments]


# POST /schools/me/assessments: Creates school assessment.
@app.post("/schools/me/assessments", status_code=201)
def create_school_assessment(
    payload: schemas.AssessmentCreate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Assessment title cannot be blank")
    school_class, subject, session, term = _validate_assessment_scope(
        school, payload.class_id, payload.subject_id, payload.session_id, payload.term_id, db
    )
    assessment = models.Assessment(
        school_id=school.id,
        class_id=school_class.id,
        subject_id=subject.id,
        session_id=session.id if session else None,
        term_id=term.id if term else None,
        title=title,
        topic=payload.topic.strip() or None,
        max_score=payload.max_score,
        created_by=current_user.id,
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)
    return {"id": assessment.id, "title": assessment.title, "max_score": assessment.max_score}


# PUT /schools/me/assessments/{assessment_id}/scores: Saves validated scores for a school assessment.
@app.put("/schools/me/assessments/{assessment_id}/scores")
def save_school_assessment_scores(
    assessment_id: str,
    payload: schemas.AssessmentScoresWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    assessment = db.query(models.Assessment).filter(
        models.Assessment.id == assessment_id,
        models.Assessment.school_id == school.id,
    ).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found")
    student_ids = [record.student_id for record in payload.records]
    if len(student_ids) != len(set(student_ids)):
        raise HTTPException(status_code=400, detail="Each student can appear only once")
    enrolled_ids = {
        student.id for student in _registered_students_for_class(school.id, assessment.class_id, db)
    }
    if any(student_id not in enrolled_ids for student_id in student_ids):
        raise HTTPException(status_code=400, detail="Scores can only be recorded for registered students in this class")
    if any(record.score > assessment.max_score for record in payload.records):
        raise HTTPException(status_code=400, detail="A score cannot exceed the assessment maximum")
    for submitted in payload.records:
        result = db.query(models.StudentAssessmentResult).filter(
            models.StudentAssessmentResult.assessment_id == assessment.id,
            models.StudentAssessmentResult.student_id == submitted.student_id,
        ).first()
        if not result:
            result = models.StudentAssessmentResult(
                assessment_id=assessment.id,
                student_id=submitted.student_id,
                graded_by=current_user.id,
            )
            db.add(result)
        result.score = submitted.score
        result.comment = submitted.comment.strip() if submitted.comment else None
        result.graded_by = current_user.id
        result.graded_at = datetime.utcnow()
    db.commit()
    return {"message": "Assessment results saved", "count": len(payload.records)}


# DELETE /schools/me/assessments/{assessment_id}: Deletes school assessment.
@app.delete("/schools/me/assessments/{assessment_id}")
def delete_school_assessment(
    assessment_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    assessment = db.query(models.Assessment).filter(
        models.Assessment.id == assessment_id,
        models.Assessment.school_id == school.id,
    ).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="Assessment not found")
    db.delete(assessment)
    db.commit()
    return {"message": "Assessment deleted"}


# Checks that timetable references stay within one school.
def _validate_timetable_scope(school, payload, db: Session):
    school_class, subject, _, _ = _validate_assessment_scope(
        school, payload.class_id, payload.subject_id, None, None, db
    )
    teacher = db.query(models.User).join(
        models.SchoolMembership,
        and_(
            models.SchoolMembership.user_id == models.User.id,
            models.SchoolMembership.school_id == school.id,
            models.SchoolMembership.is_active == True,
        ),
    ).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id
    ).filter(
        models.User.id == payload.teacher_id,
        models.Role.name == "teacher",
        models.Role.school_id == school.id,
    ).first()
    if not teacher:
        raise HTTPException(status_code=400, detail="Choose a registered teacher at this school")
    if payload.start_time >= payload.end_time:
        raise HTTPException(status_code=400, detail="The end time must be after the start time")
    return school_class, subject, teacher


# Creates or updates a validated timetable entry.
def _save_timetable_entry(school, entry, payload, db: Session):
    school_class, subject, teacher = _validate_timetable_scope(school, payload, db)
    conflicts = db.query(models.TimetableEntry).filter(
        models.TimetableEntry.school_id == school.id,
        models.TimetableEntry.weekday == payload.weekday,
        models.TimetableEntry.id != entry.id if entry else True,
    ).all()
    for existing in conflicts:
        overlaps = existing.start_time < payload.end_time and existing.end_time > payload.start_time
        if overlaps and (existing.class_id == school_class.id or existing.teacher_id == teacher.id):
            conflict = "class" if existing.class_id == school_class.id else "teacher"
            raise HTTPException(status_code=409, detail="This timetable time conflicts with another " + conflict + " entry")
    if not entry:
        entry = models.TimetableEntry(school_id=school.id)
        db.add(entry)
    entry.class_id = school_class.id
    entry.subject_id = subject.id
    entry.teacher_id = teacher.id
    entry.weekday = payload.weekday
    entry.start_time = payload.start_time
    entry.end_time = payload.end_time
    entry.room = payload.room.strip() if payload.room else None
    db.commit()
    db.refresh(entry)
    return entry


# Serializes a timetable entry for the dashboard.
def _timetable_entry_response(entry):
    return {
        "id": entry.id,
        "class_id": entry.class_id,
        "class_name": entry.school_class.name,
        "subject_id": entry.subject_id,
        "subject_name": entry.subject.name,
        "teacher_id": entry.teacher_id,
        "teacher_name": " ".join(filter(None, (entry.teacher.first_name, entry.teacher.last_name))),
        "weekday": entry.weekday,
        "start_time": entry.start_time.strftime("%H:%M"),
        "end_time": entry.end_time.strftime("%H:%M"),
        "room": entry.room,
    }


# GET /schools/me/timetable: Lists school timetable.
@app.get("/schools/me/timetable")
def list_school_timetable(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    entries = db.query(models.TimetableEntry).filter(
        models.TimetableEntry.school_id == school.id,
    ).order_by(models.TimetableEntry.weekday, models.TimetableEntry.start_time).all()
    return [_timetable_entry_response(entry) for entry in entries]


# POST /schools/me/timetable: Creates school timetable entry.
@app.post("/schools/me/timetable", status_code=201)
def create_school_timetable_entry(
    payload: schemas.TimetableEntryWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    return _timetable_entry_response(_save_timetable_entry(school, None, payload, db))


# PUT /schools/me/timetable/{entry_id}: Updates school timetable entry.
@app.put("/schools/me/timetable/{entry_id}")
def update_school_timetable_entry(
    entry_id: str,
    payload: schemas.TimetableEntryWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    entry = db.query(models.TimetableEntry).filter(
        models.TimetableEntry.id == entry_id,
        models.TimetableEntry.school_id == school.id,
    ).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Timetable entry not found")
    return _timetable_entry_response(_save_timetable_entry(school, entry, payload, db))


# DELETE /schools/me/timetable/{entry_id}: Deletes school timetable entry.
@app.delete("/schools/me/timetable/{entry_id}")
def delete_school_timetable_entry(
    entry_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    entry = db.query(models.TimetableEntry).filter(
        models.TimetableEntry.id == entry_id,
        models.TimetableEntry.school_id == school.id,
    ).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Timetable entry not found")
    db.delete(entry)
    db.commit()
    return {"message": "Timetable entry deleted"}


# PUT /schools/me/setup/levels/{level_id}: Updates school level type.
@app.put("/schools/me/setup/levels/{level_id}")
def update_school_level_type(
    level_id: str,
    payload: schemas.SchoolLevelTypeUpdate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership = _school_admin_membership(current_user, db)
    school = membership.school
    if payload.level_type not in _required_school_level_types(school.school_type):
        raise HTTPException(
            status_code=400,
            detail="Choose a level type that matches this school's selected type",
        )
    level = db.query(models.EducationalLevel).filter(
        models.EducationalLevel.id == level_id,
        models.EducationalLevel.school_id == school.id,
    ).first()
    if not level:
        raise HTTPException(status_code=404, detail="Educational level not found")
    level.level_type = payload.level_type
    tasks, progress = _update_school_setup_status(school, db)
    db.commit()
    return {
        "id": level.id,
        "name": level.name,
        "level_type": level.level_type,
        "tasks": tasks,
        "progress": progress,
        "operational": school.is_operational,
    }


# Validates school access for the older academic endpoints.
def _legacy_academic_school(current_user, db: Session, school_id: str):
    return _school_admin_membership(current_user, db, school_id).school


# POST /academic/sessions: Creates session.
@app.post("/academic/sessions")
def create_session(name: str, school_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _legacy_academic_school(current_user, db, school_id)
    s = models.AcademicSession(school_id=school_id, name=name, is_current=True)
    db.add(s)
    _update_school_setup_status(school, db)
    db.commit()
    db.refresh(s)
    return {"id": s.id, "name": s.name}


# POST /academic/terms: Creates term.
@app.post("/academic/terms")
def create_term(name: str, session_id: str, school_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _legacy_academic_school(current_user, db, school_id)
    session = db.query(models.AcademicSession).filter(
        models.AcademicSession.id == session_id,
        models.AcademicSession.school_id == school.id,
    ).first()
    if not session:
        raise HTTPException(status_code=400, detail="Choose an academic session belonging to this school")
    t = models.AcademicTerm(school_id=school_id, session_id=session_id, name=name, is_current=True)
    db.add(t)
    _update_school_setup_status(school, db)
    db.commit()
    db.refresh(t)
    return {"id": t.id, "name": t.name}


# POST /academic/levels: Creates level.
@app.post("/academic/levels")
def create_level(name: str, school_id: str, level_type: Optional[str] = None, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _legacy_academic_school(current_user, db, school_id)
    if not level_type and school.school_type in ("primary", "secondary"):
        level_type = school.school_type
    if level_type not in _required_school_level_types(school.school_type):
        raise HTTPException(status_code=400, detail="Choose a level type that matches this school's selected type")
    l = models.EducationalLevel(school_id=school_id, name=name, level_type=level_type)
    db.add(l)
    _update_school_setup_status(school, db)
    db.commit()
    db.refresh(l)
    return {"id": l.id, "name": l.name}


# POST /academic/classes: Creates class.
@app.post("/academic/classes")
def create_class(name: str, school_id: str, level_id: str = None, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _legacy_academic_school(current_user, db, school_id)
    if level_id:
        level = db.query(models.EducationalLevel).filter(
            models.EducationalLevel.id == level_id,
            models.EducationalLevel.school_id == school.id,
        ).first()
        if not level:
            raise HTTPException(status_code=400, detail="Choose an educational level belonging to this school")
        if level.level_type not in _required_school_level_types(school.school_type):
            raise HTTPException(
                status_code=400,
                detail="Choose an educational level that matches this school's selected type",
            )
    c = models.Class(school_id=school_id, name=name, level_id=level_id)
    db.add(c)
    _update_school_setup_status(school, db)
    db.commit()
    db.refresh(c)
    return {"id": c.id, "name": c.name}


# POST /academic/subjects: Creates subject.
@app.post("/academic/subjects")
def create_subject(name: str, school_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _legacy_academic_school(current_user, db, school_id)
    s = models.Subject(school_id=school_id, name=name)
    db.add(s)
    _update_school_setup_status(school, db)
    db.commit()
    db.refresh(s)
    return {"id": s.id, "name": s.name}


# Hashes an invitation token before it is stored.
def _teacher_invitation_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# Reads a teacher membership subject assignment list.
def _decode_teacher_subject_ids(value):
    try:
        result = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return list(dict.fromkeys(item for item in result if isinstance(item, str))) if isinstance(result, list) else []


# Checks a teacher role, form class, and subject assignment.
def _validate_teacher_assignment(payload, school, db: Session):
    if payload.teacher_role not in ("subject_teacher", "form_teacher"):
        raise HTTPException(status_code=422, detail="Choose a valid teacher role")
    form_class_id = payload.form_class_id if payload.teacher_role == "form_teacher" else None
    if payload.teacher_role == "form_teacher":
        school_class = db.query(models.Class).filter(
            models.Class.id == form_class_id,
            models.Class.school_id == school.id,
        ).first()
        if not school_class:
            raise HTTPException(status_code=422, detail="Choose a form class from this school")
    subject_ids = list(dict.fromkeys(payload.subject_ids))
    if subject_ids:
        valid_count = db.query(models.Subject).filter(
            models.Subject.school_id == school.id,
            models.Subject.id.in_(subject_ids),
        ).count()
        if valid_count != len(subject_ids):
            raise HTTPException(status_code=422, detail="Choose subjects from this school")
    return payload.teacher_role, form_class_id, subject_ids


# Identifies whether an invitation token is stored as a digest.
def _is_teacher_invitation_digest(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)


# Finds an invitation by its token, optionally locking the row.
def _get_teacher_invitation(token: str, db: Session, lock: bool = False):
    if not token or len(token) < 20 or len(token) > 200:
        raise HTTPException(status_code=404, detail="Invitation not found or no longer available")
    query = db.query(models.Invitation).filter(
        models.Invitation.token == _teacher_invitation_digest(token)
    )
    if lock:
        query = query.with_for_update()
    invitation = query.first()
    if not invitation or invitation.status != "pending":
        raise HTTPException(status_code=404, detail="Invitation not found or no longer available")
    if invitation.expires_at <= datetime.utcnow():
        invitation.status = "expired"
        db.commit()
        raise HTTPException(status_code=410, detail="This invitation has expired")
    if (
        invitation.role.name != "teacher"
        or invitation.role.school_id != invitation.school_id
        or invitation.school.status != "approved"
    ):
        raise HTTPException(status_code=404, detail="Invitation not found or no longer available")
    return invitation


# POST /staff/invite: Creates an invitation for staff.
@app.post("/staff/invite", status_code=201)
def invite_staff(
    payload: schemas.StaffInvitationCreate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    email = str(payload.email).strip().lower()
    assignment_role, form_class_id, subject_ids = _validate_teacher_assignment(payload, school, db)
    teacher_role = db.query(models.Role).filter(
        models.Role.name == "teacher",
        models.Role.school_id == school.id,
    ).first()
    if not teacher_role:
        teacher_role = models.Role(name="teacher", school_id=school.id)
        db.add(teacher_role)
        db.flush()

    active_membership = db.query(models.SchoolMembership).join(
        models.User, models.User.id == models.SchoolMembership.user_id
    ).filter(
        models.SchoolMembership.school_id == school.id,
        models.SchoolMembership.is_active == True,
        func.lower(models.User.email) == email,
    ).first()
    if active_membership:
        db.rollback()
        raise HTTPException(status_code=409, detail="This person is already an active member of this school")

    existing_pending = db.query(models.Invitation).filter(
        models.Invitation.school_id == school.id,
        models.Invitation.role_id == teacher_role.id,
        func.lower(models.Invitation.email) == email,
        models.Invitation.status == "pending",
        models.Invitation.expires_at > datetime.utcnow(),
    ).first()
    if existing_pending:
        db.rollback()
        raise HTTPException(status_code=409, detail="A pending invitation already exists for this email")

    raw_token = secrets.token_urlsafe(32)
    invitation = models.Invitation(
        school_id=school.id,
        email=email,
        role_id=teacher_role.id,
        teacher_role=assignment_role,
        form_class_id=form_class_id,
        subject_ids=json.dumps(subject_ids),
        invited_by=current_user.id,
        token=_teacher_invitation_digest(raw_token),
        expires_at=datetime.utcnow() + timedelta(days=7),
        status="pending",
    )
    db.add(invitation)
    try:
        db.commit()
        db.refresh(invitation)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An invitation could not be created for this email")
    return {
        "invitation_id": invitation.id,
        "token": raw_token,
        "email": invitation.email,
        "school_name": school.name,
        "expires_at": invitation.expires_at,
    }


# GET /staff/teachers: Lists school teachers.
@app.get("/staff/teachers")
def list_school_teachers(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    now = datetime.utcnow()
    classes = db.query(models.Class).filter(
        models.Class.school_id == school.id,
    ).order_by(models.Class.name).all()
    subjects = db.query(models.Subject).filter(
        models.Subject.school_id == school.id,
    ).order_by(models.Subject.name).all()
    class_names = {item.id: item.name for item in classes}
    subject_names = {item.id: item.name for item in subjects}

    def assignment_details(teacher_role, form_class_id, subject_ids):
        selected_subject_ids = [
            item for item in _decode_teacher_subject_ids(subject_ids)
            if item in subject_names
        ]
        return {
            "teacher_role": teacher_role or "unassigned",
            "form_class_id": form_class_id,
            "form_class": class_names.get(form_class_id),
            "subject_ids": selected_subject_ids,
            "subjects": [subject_names[item] for item in selected_subject_ids],
        }

    teacher_role = db.query(models.Role).filter(
        models.Role.name == "teacher",
        models.Role.school_id == school.id,
    ).first()
    invitations = []
    if teacher_role:
        rows = db.query(models.Invitation).filter(
            models.Invitation.school_id == school.id,
            models.Invitation.role_id == teacher_role.id,
            models.Invitation.status == "pending",
        ).order_by(models.Invitation.created_at.desc()).all()
        for invitation in rows:
            if invitation.expires_at <= now:
                invitation.status = "expired"
                continue
            if not _is_teacher_invitation_digest(invitation.token):
                invitation.status = "revoked"
                continue
            invitations.append({
                "id": invitation.id,
                "email": invitation.email,
                "status": "pending",
                "created_at": invitation.created_at,
                "expires_at": invitation.expires_at,
                **assignment_details(invitation.teacher_role, invitation.form_class_id, invitation.subject_ids),
            })
        if any(invitation.status in ("expired", "revoked") for invitation in rows):
            db.commit()

    registered = db.query(models.User, models.SchoolMembership).join(
        models.SchoolMembership, models.SchoolMembership.user_id == models.User.id
    ).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id
    ).filter(
        models.SchoolMembership.school_id == school.id,
        models.SchoolMembership.is_active == True,
        models.Role.name == "teacher",
        models.Role.school_id == school.id,
    ).order_by(models.User.last_name, models.User.first_name).all()
    return {
        "pending": invitations,
        "registered": [{
            "id": user.id,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
            "phone": user.phone,
            "joined_at": membership.joined_at,
            **assignment_details(membership.teacher_role, membership.form_class_id, membership.subject_ids),
        } for user, membership in registered],
        "options": {
            "classes": [{"id": item.id, "name": item.name} for item in classes],
            "subjects": [{"id": item.id, "name": item.name} for item in subjects],
        },
    }


# PUT /staff/teachers/{teacher_id}/assignment: Updates staff teacher assignment.
@app.put("/staff/teachers/{teacher_id}/assignment")
def update_staff_teacher_assignment(
    teacher_id: str,
    payload: schemas.StaffTeacherAssignmentWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    membership = db.query(models.SchoolMembership).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).filter(
        models.SchoolMembership.user_id == teacher_id,
        models.SchoolMembership.school_id == school.id,
        models.SchoolMembership.is_active == True,
        models.Role.name == "teacher",
        models.Role.school_id == school.id,
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Registered teacher not found")
    teacher_role, form_class_id, subject_ids = _validate_teacher_assignment(payload, school, db)
    membership.teacher_role = teacher_role
    membership.form_class_id = form_class_id
    membership.subject_ids = json.dumps(subject_ids)
    db.commit()
    return {"id": teacher_id, "message": "Teacher assignment updated"}


# GET /teachers/me/assignments: Returns the current user's teacher assignments.
@app.get("/teachers/me/assignments")
def get_my_teacher_assignments(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership = db.query(models.SchoolMembership).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).filter(
        models.SchoolMembership.user_id == current_user.id,
        models.SchoolMembership.is_active == True,
        models.Role.name == "teacher",
        models.Role.school_id == models.SchoolMembership.school_id,
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Active teacher membership not found")
    subject_ids = _decode_teacher_subject_ids(membership.subject_ids)
    subjects = db.query(models.Subject).filter(
        models.Subject.school_id == membership.school_id,
        models.Subject.id.in_(subject_ids),
    ).all() if subject_ids else []
    school_class = db.query(models.Class).filter(
        models.Class.id == membership.form_class_id,
        models.Class.school_id == membership.school_id,
    ).first() if membership.form_class_id else None
    return {
        "teacher_role": membership.teacher_role or "unassigned",
        "form_class": school_class.name if school_class else None,
        "subjects": [subject.name for subject in subjects],
    }


# Checks which assigned class subjects a teacher may manage.
def _teacher_class_subject_access(current_user, class_id, db: Session):
    school_class = db.query(models.Class).filter(models.Class.id == class_id).first()
    if not school_class:
        raise HTTPException(status_code=404, detail="Class not found for this teacher")
    membership = db.query(models.SchoolMembership).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).filter(
        models.SchoolMembership.user_id == current_user.id,
        models.SchoolMembership.school_id == school_class.school_id,
        models.SchoolMembership.is_active == True,
        models.Role.name == "teacher",
        models.Role.school_id == school_class.school_id,
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Class not found for this teacher")
    assigned_subject_ids = set(_decode_teacher_subject_ids(membership.subject_ids))
    timetable_subject_ids = {
        row[0] for row in db.query(models.TimetableEntry.subject_id).filter(
            models.TimetableEntry.school_id == school_class.school_id,
            models.TimetableEntry.class_id == class_id,
            models.TimetableEntry.teacher_id == current_user.id,
        ).all()
    }
    if membership.teacher_role == "form_teacher" and membership.form_class_id == class_id:
        class_subject_ids = {
            row[0] for row in db.query(models.ClassSubject.subject_id).filter(
                models.ClassSubject.class_id == class_id,
            ).all()
        }
        allowed_subject_ids = class_subject_ids & assigned_subject_ids if assigned_subject_ids else class_subject_ids
    else:
        allowed_subject_ids = timetable_subject_ids & assigned_subject_ids if assigned_subject_ids else timetable_subject_ids
    if not allowed_subject_ids:
        raise HTTPException(status_code=403, detail="This class has not been assigned to your teacher account")
    return membership, school_class, allowed_subject_ids


# Loads the authenticated teacher and their school membership.
def _teacher_account_context(current_user, db: Session):
    if current_user.role != "teacher":
        raise HTTPException(status_code=403, detail="Teacher accounts only")
    membership = db.query(models.SchoolMembership).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).filter(
        models.SchoolMembership.user_id == current_user.id,
        models.Role.name == "teacher",
        models.Role.school_id == models.SchoolMembership.school_id,
    ).order_by(models.SchoolMembership.is_active.desc(), models.SchoolMembership.created_at.desc()).first()
    if not membership or not membership.school:
        raise HTTPException(status_code=403, detail="Teacher school membership not found")
    return membership, membership.school


# Rejects profile changes for inactive teacher accounts.
def _require_active_teacher_account(current_user, membership, school):
    if not current_user.is_active or not membership.is_active or school.status == "suspended":
        raise HTTPException(status_code=403, detail="This teacher account is not active")


# Builds the safe, read-only account details response.
def _teacher_account_payload(current_user, membership, school, db: Session):
    subject_ids = _decode_teacher_subject_ids(membership.subject_ids)
    subjects = db.query(models.Subject).filter(
        models.Subject.school_id == school.id,
        models.Subject.id.in_(subject_ids or [""]),
    ).order_by(models.Subject.name).all()
    form_class = db.query(models.Class).filter(
        models.Class.id == membership.form_class_id,
        models.Class.school_id == school.id,
    ).first() if membership.form_class_id else None
    if not current_user.is_active or school.status == "suspended":
        account_status = "Suspended"
    elif not membership.is_active:
        account_status = "Inactive"
    else:
        account_status = "Active"
    designation = {
        "form_teacher": "Form teacher",
        "subject_teacher": "Subject teacher",
    }.get(membership.teacher_role or "", "Not assigned")
    return {
        "id": current_user.id,
        "first_name": current_user.first_name,
        "last_name": current_user.last_name,
        "full_name": " ".join(part for part in (current_user.first_name, current_user.last_name) if part),
        "email": current_user.email,
        "email_verified": bool(current_user.email_verified),
        "phone": current_user.phone,
        "profile_picture_url": "/teachers/me/account/profile-picture" if current_user.profile_picture_key else None,
        "staff_id": None,
        "designation": designation,
        "department": None,
        "role": "Teacher",
        "account_status": account_status,
        "school": {"id": school.id, "name": school.name, "status": school.status},
        "form_class": form_class.name if form_class else None,
        "subjects": [subject.name for subject in subjects],
        "created_at": current_user.created_at,
        "joined_at": membership.joined_at,
        "last_login": current_user.last_login,
    }


# GET /teachers/me/account: Returns the authenticated teacher account details.
@app.get("/teachers/me/account")
def get_my_teacher_account(current_user=Depends(get_current_user), db: Session=Depends(get_db)):
    membership, school = _teacher_account_context(current_user, db)
    return _teacher_account_payload(current_user, membership, school, db)


# PUT /teachers/me/account: Updates permitted personal fields on the authenticated teacher account.
@app.put("/teachers/me/account")
def update_my_teacher_account(
    payload: schemas.TeacherProfileUpdate,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    membership, school = _teacher_account_context(current_user, db)
    _require_active_teacher_account(current_user, membership, school)
    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()
    if not first_name or not last_name:
        raise HTTPException(status_code=422, detail="First and last name are required")
    current_user.first_name = first_name
    current_user.last_name = last_name
    current_user.phone = payload.phone.strip() or None if payload.phone is not None else None
    db.commit()
    db.refresh(current_user)
    return _teacher_account_payload(current_user, membership, school, db)


# GET /teachers/me/account/profile-picture: Returns the current user's teacher profile picture.
@app.get("/teachers/me/account/profile-picture")
def get_my_teacher_profile_picture(current_user=Depends(get_current_user), db: Session=Depends(get_db)):
    _teacher_account_context(current_user, db)
    if not current_user.profile_picture_key:
        raise HTTPException(status_code=404, detail="No profile picture has been uploaded")
    path = _teacher_profile_picture_path(current_user.profile_picture_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Profile picture not found")
    suffix = path.suffix.lower()
    media_type = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(suffix)
    return FileResponse(path, media_type=media_type)


# POST /teachers/me/account/profile-picture: Uploads the current user's teacher profile picture.
@app.post("/teachers/me/account/profile-picture")
async def upload_my_teacher_profile_picture(
    file: UploadFile = File(...),
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    membership, school = _teacher_account_context(current_user, db)
    _require_active_teacher_account(current_user, membership, school)
    suffix = Path(file.filename or "").suffix.lower()
    signatures = {
        ".png": (bytes.fromhex("89504e470d0a1a0a"), "image/png"),
        ".jpg": (bytes.fromhex("ffd8ff"), "image/jpeg"),
        ".jpeg": (bytes.fromhex("ffd8ff"), "image/jpeg"),
        ".webp": (b"RIFF", "image/webp"),
    }
    if suffix not in signatures:
        raise HTTPException(status_code=415, detail="Choose a PNG, JPEG, or WebP image")
    file_bytes = await file.read(5 * 1024 * 1024 + 1)
    if len(file_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Profile pictures must be 5 MB or smaller")
    signature, expected_type = signatures[suffix]
    valid_signature = file_bytes.startswith(signature)
    if suffix == ".webp":
        valid_signature = valid_signature and len(file_bytes) >= 12 and file_bytes[8:12] == b"WEBP"
    if not valid_signature or file.content_type not in (expected_type, "application/octet-stream"):
        raise HTTPException(status_code=415, detail="The uploaded image is not a valid supported image")
    PROFILE_PICTURE_DIR.mkdir(parents=True, exist_ok=True)
    storage_key = _uuid.uuid4().hex + suffix
    path = _teacher_profile_picture_path(storage_key)
    path.write_bytes(file_bytes)
    old_key = current_user.profile_picture_key
    current_user.profile_picture_key = storage_key
    try:
        db.commit()
        db.refresh(current_user)
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    if old_key and old_key != storage_key:
        _teacher_profile_picture_path(old_key).unlink(missing_ok=True)
    return {"profile_picture_url": "/teachers/me/account/profile-picture"}


# PUT /teachers/me/account/password: Verifies the current password before saving a new one.
@app.put("/teachers/me/account/password")
def change_my_teacher_password(
    payload: schemas.TeacherPasswordChange,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    membership, school = _teacher_account_context(current_user, db)
    _require_active_teacher_account(current_user, membership, school)
    if not auth.verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if payload.new_password != payload.confirm_password:
        raise HTTPException(status_code=400, detail="New passwords do not match")
    if len(payload.new_password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail="Password must be at most 72 bytes")
    if auth.verify_password(payload.new_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Choose a password different from your current password")
    current_user.password_hash = auth.hash_password(payload.new_password)
    db.commit()
    return {"message": "Password updated. Other active sessions cannot be revoked by this app."}


# Loads or creates the user notification preference record.
def _teacher_preferences_record(current_user, db: Session):
    preferences = db.query(models.UserNotificationPreference).filter(
        models.UserNotificationPreference.user_id == current_user.id,
    ).first()
    if not preferences:
        preferences = models.UserNotificationPreference(user_id=current_user.id)
        db.add(preferences)
        db.commit()
        db.refresh(preferences)
    return preferences


# GET /teachers/me/account/preferences: Returns the authenticated teacher notification preferences.
@app.get("/teachers/me/account/preferences")
def get_my_teacher_preferences(current_user=Depends(get_current_user), db: Session=Depends(get_db)):
    membership, school = _teacher_account_context(current_user, db)
    _require_active_teacher_account(current_user, membership, school)
    preferences = _teacher_preferences_record(current_user, db)
    return {
        "in_app_notifications": preferences.in_app_notifications,
        "assignment_notifications": preferences.assignment_notifications,
        "announcement_notifications": preferences.announcement_notifications,
        "timetable_change_notifications": preferences.timetable_change_notifications,
        "school_update_notifications": preferences.school_update_notifications,
    }


# PUT /teachers/me/account/preferences: Saves the authenticated teacher notification preferences.
@app.put("/teachers/me/account/preferences")
def update_my_teacher_preferences(
    payload: schemas.TeacherNotificationPreferencesUpdate,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    membership, school = _teacher_account_context(current_user, db)
    _require_active_teacher_account(current_user, membership, school)
    preferences = _teacher_preferences_record(current_user, db)
    for field in (
        "in_app_notifications",
        "assignment_notifications",
        "announcement_notifications",
        "timetable_change_notifications",
        "school_update_notifications",
    ):
        setattr(preferences, field, getattr(payload, field))
    db.commit()
    db.refresh(preferences)
    return {
        "in_app_notifications": preferences.in_app_notifications,
        "assignment_notifications": preferences.assignment_notifications,
        "announcement_notifications": preferences.announcement_notifications,
        "timetable_change_notifications": preferences.timetable_change_notifications,
        "school_update_notifications": preferences.school_update_notifications,
    }



# GET /teachers/me/classes: Lists the classes assigned to the authenticated teacher.
@app.get("/teachers/me/classes")
def list_my_teacher_classes(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership = db.query(models.SchoolMembership).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).filter(
        models.SchoolMembership.user_id == current_user.id,
        models.SchoolMembership.is_active == True,
        models.Role.name == "teacher",
        models.Role.school_id == models.SchoolMembership.school_id,
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Active teacher membership not found")
    assigned_subject_ids = set(_decode_teacher_subject_ids(membership.subject_ids))
    class_subjects = {}
    for class_id, subject_id in db.query(
        models.TimetableEntry.class_id, models.TimetableEntry.subject_id,
    ).filter(
        models.TimetableEntry.teacher_id == current_user.id,
        models.TimetableEntry.school_id == membership.school_id,
    ).all():
        if not assigned_subject_ids or subject_id in assigned_subject_ids:
            class_subjects.setdefault(class_id, set()).add(subject_id)
    if membership.teacher_role == "form_teacher" and membership.form_class_id:
        form_subjects = {
            row[0] for row in db.query(models.ClassSubject.subject_id).filter(
                models.ClassSubject.class_id == membership.form_class_id,
            ).all()
        }
        if assigned_subject_ids:
            form_subjects &= assigned_subject_ids
        class_subjects.setdefault(membership.form_class_id, set()).update(form_subjects)
    classes = db.query(models.Class).filter(
        models.Class.school_id == membership.school_id,
        models.Class.id.in_(list(class_subjects) or [""]),
    ).order_by(models.Class.name).all()
    return [{
        "id": item.id,
        "name": item.name,
        "subjects": [{"id": subject.id, "name": subject.name} for subject in db.query(models.Subject).filter(
            models.Subject.school_id == membership.school_id,
            models.Subject.id.in_(class_subjects[item.id] or [""]),
        ).order_by(models.Subject.name).all()],
    } for item in classes]


# GET /teachers/me/classes/{class_id}/materials: Lists materials for an assigned teacher class.
@app.get("/teachers/me/classes/{class_id}/materials")
def list_my_teacher_class_materials(
    class_id: str,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    _, school_class, subject_ids = _teacher_class_subject_access(current_user, class_id, db)
    materials = db.query(models.ClassMaterial).filter(
        models.ClassMaterial.class_id == class_id,
        models.ClassMaterial.subject_id.in_(subject_ids),
    ).order_by(models.ClassMaterial.created_at.desc()).all()
    return {"class": {"id": school_class.id, "name": school_class.name}, "materials": [_class_material_response(item) for item in materials]}


# POST /teachers/me/classes/{class_id}/materials: Publishes a material to an assigned class.
@app.post("/teachers/me/classes/{class_id}/materials", status_code=201)
async def create_my_teacher_class_material(
    class_id: str,
    subject_id: str = Form(...),
    kind: str = Form(...),
    title: str = Form(..., max_length=160),
    topic: str = Form(..., max_length=160),
    content: str = Form("", max_length=10000),
    due_at: Optional[str] = Form(None),
    file: UploadFile = File(...),
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    _, school_class, allowed_subject_ids = _teacher_class_subject_access(current_user, class_id, db)
    subject = db.query(models.Subject).filter(
        models.Subject.id == subject_id,
        models.Subject.school_id == school_class.school_id,
    ).first()
    if not subject or subject_id not in allowed_subject_ids:
        raise HTTPException(status_code=403, detail="This subject is not assigned to you for the selected class")
    if kind not in ("note", "homework"):
        raise HTTPException(status_code=422, detail="Choose note or homework")
    title = title.strip()
    topic = topic.strip()
    if not title:
        raise HTTPException(status_code=422, detail="A title is required")
    if not topic:
        raise HTTPException(status_code=422, detail="A topic is required")
    if not file.filename or Path(file.filename).suffix.lower() != ".pdf" or file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(status_code=415, detail="Upload a PDF file")
    file_bytes = await file.read(15 * 1024 * 1024 + 1)
    if len(file_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="PDF files must be 15 MB or smaller")
    if not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid PDF")
    due_value = None
    if due_at:
        try:
            due_value = datetime.fromisoformat(due_at.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            raise HTTPException(status_code=422, detail="Enter a valid homework due date")
    MATERIAL_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    storage_key = _uuid.uuid4().hex + ".pdf"
    stored_path = _material_storage_path(storage_key)
    stored_path.write_bytes(file_bytes)
    material = models.ClassMaterial(
        school_id=school_class.school_id,
        class_id=class_id,
        subject_id=subject_id,
        kind=kind,
        title=title,
        topic=topic,
        content=content.strip(),
        due_at=due_value if kind == "homework" else None,
        created_by=current_user.id,
        file_name=Path(file.filename).name[:255],
        storage_key=storage_key,
    )
    db.add(material)
    try:
        db.commit()
        db.refresh(material)
    except Exception:
        db.rollback()
        stored_path.unlink(missing_ok=True)
        raise
    return _class_material_response(material)


# GET /teachers/me/classes/{class_id}/assessments: Lists assessments for an assigned teacher class.
@app.get("/teachers/me/classes/{class_id}/assessments")
def list_my_teacher_class_assessments(
    class_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _, school_class, subject_ids = _teacher_class_subject_access(current_user, class_id, db)
    assessments = db.query(models.Assessment).filter(
        models.Assessment.school_id == school_class.school_id,
        models.Assessment.class_id == class_id,
        models.Assessment.subject_id.in_(subject_ids),
    ).order_by(models.Assessment.created_at.desc()).all()
    return [{
        "id": item.id,
        "title": item.title,
        "topic": item.topic or "General",
        "subject_id": item.subject_id,
        "subject_name": item.subject.name if item.subject else "",
        "max_score": item.max_score,
        "created_at": item.created_at,
    } for item in assessments]


# POST /teachers/me/classes/{class_id}/assessments: Creates an assessment for an assigned teacher class.
@app.post("/teachers/me/classes/{class_id}/assessments", status_code=201)
def create_my_teacher_class_assessment(
    class_id: str,
    payload: schemas.TeacherAssessmentCreate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership, school_class, allowed_subject_ids = _teacher_class_subject_access(current_user, class_id, db)
    if payload.subject_id not in allowed_subject_ids:
        raise HTTPException(status_code=403, detail="This subject is not assigned to you for the selected class")
    school = db.query(models.School).filter(models.School.id == membership.school_id).first()
    title = payload.title.strip()
    topic = payload.topic.strip()
    if not title or not topic:
        raise HTTPException(status_code=422, detail="A title and topic are required")
    _, subject, session, term = _validate_assessment_scope(
        school, class_id, payload.subject_id, payload.session_id, payload.term_id, db
    )
    assessment = models.Assessment(
        school_id=school.id,
        class_id=school_class.id,
        subject_id=subject.id,
        session_id=session.id if session else None,
        term_id=term.id if term else None,
        title=title,
        topic=topic,
        max_score=payload.max_score,
        created_by=current_user.id,
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)
    return {
        "id": assessment.id,
        "title": assessment.title,
        "topic": assessment.topic,
        "subject_id": assessment.subject_id,
        "subject_name": subject.name,
        "max_score": assessment.max_score,
    }


# GET /students/me/materials/{material_id}/download: Serves a class PDF only to a student enrolled in its class.
@app.get("/students/me/materials/{material_id}/download")
def download_student_material(
    material_id: str,
    current_user=Depends(get_current_user),
    db: Session=Depends(get_db),
):
    material = db.query(models.ClassMaterial).join(
        models.StudentEnrollment,
        and_(
            models.StudentEnrollment.assigned_class_id == models.ClassMaterial.class_id,
            models.StudentEnrollment.school_id == models.ClassMaterial.school_id,
        ),
    ).join(
        models.SchoolMembership,
        and_(
            models.SchoolMembership.user_id == current_user.id,
            models.SchoolMembership.school_id == models.ClassMaterial.school_id,
            models.SchoolMembership.is_active == True,
        ),
    ).join(
        models.Role, models.Role.id == models.SchoolMembership.role_id,
    ).join(
        models.ClassSubject,
        and_(
            models.ClassSubject.class_id == models.ClassMaterial.class_id,
            models.ClassSubject.subject_id == models.ClassMaterial.subject_id,
        ),
    ).filter(
        models.ClassMaterial.id == material_id,
        models.StudentEnrollment.user_id == current_user.id,
        models.StudentEnrollment.status == "approved",
        models.Role.name == "student",
        models.Role.school_id == models.ClassMaterial.school_id,
    ).first()
    if not material or not (material.storage_key or material.file_path):
        raise HTTPException(status_code=404, detail="Material PDF not found")
    stored_path = _material_storage_path(material.storage_key) if material.storage_key else Path(material.file_path)
    if not stored_path.is_file():
        raise HTTPException(status_code=404, detail="Material PDF not found")
    return FileResponse(stored_path, media_type="application/pdf", filename=material.file_name or "class-material.pdf")


# POST /staff/invitations/{invitation_id}/revoke: Revokes staff invitation.
@app.post("/staff/invitations/{invitation_id}/revoke")
def revoke_staff_invitation(
    invitation_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    invitation = db.query(models.Invitation).join(
        models.Role, models.Role.id == models.Invitation.role_id
    ).filter(
        models.Invitation.id == invitation_id,
        models.Invitation.school_id == school.id,
        models.Role.name == "teacher",
        models.Role.school_id == school.id,
    ).first()
    if not invitation:
        raise HTTPException(status_code=404, detail="Pending invitation not found")
    if invitation.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending invitations can be revoked")
    invitation.status = "revoked"
    db.commit()
    return {"id": invitation.id, "status": invitation.status}


# POST /staff/invitations/{invitation_id}/rotate: Rotates staff invitation.
@app.post("/staff/invitations/{invitation_id}/rotate")
def rotate_staff_invitation(
    invitation_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    invitation = db.query(models.Invitation).join(
        models.Role, models.Role.id == models.Invitation.role_id
    ).filter(
        models.Invitation.id == invitation_id,
        models.Invitation.school_id == school.id,
        models.Role.name == "teacher",
        models.Role.school_id == school.id,
    ).with_for_update().first()
    if not invitation:
        raise HTTPException(status_code=404, detail="Pending invitation not found")
    if invitation.status != "pending":
        raise HTTPException(status_code=409, detail="Only pending invitations can be regenerated")
    if invitation.expires_at <= datetime.utcnow():
        invitation.status = "expired"
        db.commit()
        raise HTTPException(status_code=409, detail="Expired invitations cannot be regenerated")
    if not _is_teacher_invitation_digest(invitation.token):
        invitation.status = "revoked"
        db.commit()
        raise HTTPException(status_code=409, detail="This invitation cannot be regenerated")

    raw_token = secrets.token_urlsafe(32)
    invitation.token = _teacher_invitation_digest(raw_token)
    invitation.expires_at = datetime.utcnow() + timedelta(days=7)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A new invitation link could not be generated")
    return {
        "invitation_id": invitation.id,
        "token": raw_token,
        "email": invitation.email,
        "school_name": school.name,
        "expires_at": invitation.expires_at,
    }


# POST /staff/invitations/preview: Previews staff invitation.
@app.post("/staff/invitations/preview")
def preview_staff_invitation(payload: schemas.StaffInvitationPreview, db: Session = Depends(get_db)):
    invitation = _get_teacher_invitation(payload.token, db)
    return {
        "email": invitation.email,
        "school_name": invitation.school.name,
        "expires_at": invitation.expires_at,
    }


# POST /staff/invitations/accept: Accepts staff invitation.
@app.post("/staff/invitations/accept")
def accept_staff_invitation(
    payload: schemas.StaffInvitationAccept,
    current_user=Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    invitation = _get_teacher_invitation(payload.token, db, lock=True)
    email = invitation.email.strip().lower()
    existing_user = db.query(models.User).filter(func.lower(models.User.email) == email).first()

    if existing_user:
        if not current_user or current_user.id != existing_user.id:
            raise HTTPException(
                status_code=409,
                detail="Sign in with the invited email address, then reopen this invitation.",
            )
        user = existing_user
    else:
        if current_user:
            raise HTTPException(status_code=403, detail="Sign out before creating the invited teacher account")
        if not payload.first_name or not payload.last_name or not payload.password:
            raise HTTPException(status_code=422, detail="Name and password are required to create a teacher account")
        if not payload.first_name.strip() or not payload.last_name.strip():
            raise HTTPException(status_code=422, detail="Teacher names cannot be blank")
        if len(payload.password.encode("utf-8")) > 72:
            raise HTTPException(status_code=422, detail="Password must be at most 72 bytes")
        if payload.password != payload.confirm_password:
            raise HTTPException(status_code=400, detail="Passwords do not match")
        user = models.User(
            email=email,
            first_name=payload.first_name.strip(),
            last_name=payload.last_name.strip(),
            role="teacher",
            password_hash=auth.hash_password(payload.password),
            email_verified=False,
            is_active=True,
        )
        db.add(user)
        db.flush()

    membership = db.query(models.SchoolMembership).filter(
        models.SchoolMembership.user_id == user.id,
        models.SchoolMembership.school_id == invitation.school_id,
    ).first()
    if membership and membership.is_active:
        if membership.role.name != "teacher" or membership.role.school_id != invitation.school_id:
            raise HTTPException(status_code=409, detail="This account already has an active non-teacher role at this school")
    elif membership:
        membership.role_id = invitation.role_id
        membership.is_active = True
        membership.invited_by = invitation.invited_by
        membership.joined_at = datetime.utcnow()
    else:
        membership = models.SchoolMembership(
            user_id=user.id,
            school_id=invitation.school_id,
            role_id=invitation.role_id,
            is_active=True,
            invited_by=invitation.invited_by,
            joined_at=datetime.utcnow(),
        )
        db.add(membership)

    membership.teacher_role = invitation.teacher_role or "subject_teacher"
    membership.form_class_id = invitation.form_class_id if membership.teacher_role == "form_teacher" else None
    membership.subject_ids = json.dumps(_decode_teacher_subject_ids(invitation.subject_ids))

    user.role = "teacher"
    invitation.status = "accepted"
    invitation.accepted_at = datetime.utcnow()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This invitation was already accepted or the account could not be activated")
    return {
        "message": "Teacher membership activated",
        "school_name": invitation.school.name,
        "email": email,
    }


# POST /students/import: Imports students.
@app.post("/students/import")
def import_students(
    school_id: str,
    students: List[schemas.StudentApplicationCreate] = Body(...),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db, school_id).school
    try:
        for student in students:
            _new_student_application(student, school, db)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="The student applications could not be recorded")
    return {"created": len(students), "status": "pending"}

# GET /notifications: Lists the authenticated user notifications allowed by their preferences.
@app.get("/notifications")
def get_notifications(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    preferences = db.query(models.UserNotificationPreference).filter(
        models.UserNotificationPreference.user_id == current_user.id,
    ).first()
    if preferences and not preferences.in_app_notifications:
        return []
    notifs = db.query(models.Notification).filter(models.Notification.user_id == current_user.id).order_by(models.Notification.created_at.desc()).all()
    category_preference = {
        "assignment": "assignment_notifications",
        "announcement": "announcement_notifications",
        "timetable_change": "timetable_change_notifications",
        "school_update": "school_update_notifications",
    }
    if preferences:
        notifs = [
            item for item in notifs
            if getattr(preferences, category_preference.get(item.type or "school_update", "school_update_notifications"))
        ]
    return [{"id": n.id, "title": n.title, "message": n.message, "type": n.type, "is_read": n.is_read, "created_at": n.created_at} for n in notifs]


# POST /notifications/{nid}/read: Marks read.
@app.post("/notifications/{nid}/read")
def mark_read(nid: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    n = db.query(models.Notification).filter(models.Notification.id == nid, models.Notification.user_id == current_user.id).first()
    if not n:
        raise HTTPException(status_code=404, detail="Not found")
    n.is_read = True
    db.commit()
    return {"message": "ok"}


# GET /plans: Lists plans.
@app.get("/plans")
def list_plans(db: Session = Depends(get_db)):
    plans = db.query(models.SubscriptionPlan).filter(models.SubscriptionPlan.is_active == True).all()
    return [{"id": p.id, "name": p.name, "description": p.description, "billing_cycle": p.billing_cycle, "price": p.price, "currency": p.currency, "max_students": p.max_students, "max_teachers": p.max_teachers} for p in plans]


# POST /subscriptions: Creates subscription.
@app.post("/subscriptions")
def create_subscription(plan_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    membership = db.query(models.SchoolMembership).filter(models.SchoolMembership.user_id == current_user.id).first()
    if not membership:
        raise HTTPException(status_code=400, detail="No school membership")
    school = membership.school
    if school.status != "approved":
        raise HTTPException(status_code=400, detail="School not approved")
    plan = db.query(models.SubscriptionPlan).filter(models.SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    sub = models.Subscription(school_id=school.id, plan_id=plan.id, status="pending")
    db.add(sub)
    school.subscription_status = "pending"
    db.commit()
    db.refresh(sub)
    return {"subscription_id": sub.id, "status": sub.status}


# POST /payments/init: Initializes payment.
@app.post("/payments/init")
def init_payment(subscription_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    sub = db.query(models.Subscription).filter(models.Subscription.id == subscription_id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription not found")
    plan = sub.plan
    import secrets as _s
    ref = "PAY-" + _s.token_hex(8)
    payment = models.Payment(subscription_id=sub.id, school_id=sub.school_id, amount=plan.price, currency=plan.currency, provider="paystack", provider_reference=ref, status="pending", idempotency_key=ref)
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return {"payment_reference": ref, "amount": plan.price, "currency": plan.currency}


# POST /payments/verify/{reference}: Verifies payment.
@app.post("/payments/verify/{reference}")
def verify_payment(reference: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    payment = db.query(models.Payment).filter(models.Payment.provider_reference == reference).first()
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status == "success":
        return {"message": "Already verified", "status": "success"}
    payment.status = "success"
    payment.paid_at = datetime.utcnow()
    sub = payment.subscription
    sub.status = "active"
    sub.start_date = datetime.utcnow()
    school = db.query(models.School).filter(models.School.id == sub.school_id).first()
    school.subscription_status = "active"
    db.commit()
    notif = models.Notification(user_id=current_user.id, title="Payment confirmed", message="Subscription activated", type="school_update")
    db.add(notif)
    db.commit()
    return {"message": "Payment verified", "status": "success"}


# POST /payments/webhook: Marks a payment and its subscription as paid when the reference is known.
@app.post("/payments/webhook")
def payment_webhook(payload: dict, db: Session = Depends(get_db)):
    ref = payload.get("reference")
    if not ref:
        raise HTTPException(status_code=400, detail="Missing reference")
    payment = db.query(models.Payment).filter(models.Payment.provider_reference == ref).first()
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status != "success":
        payment.status = "success"
        payment.paid_at = datetime.utcnow()
        sub = payment.subscription
        sub.status = "active"
        sub.start_date = datetime.utcnow()
        school = db.query(models.School).filter(models.School.id == sub.school_id).first()
        school.subscription_status = "active"
        db.commit()
    return {"message": "ok"}

# Checks whether a user has platform administrator privileges.
def _is_platform_admin(user, db):
    for pr in user.platform_roles:
        if pr.role and pr.role.name in ("super_admin", "verification_officer"):
            return True
    return False


# GET /admin/stats: Returns platform administrator statistics.
@app.get("/admin/stats")
def admin_stats(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if not _is_platform_admin(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required")
    apps = db.query(models.SchoolApplication).all()
    return {
        "total_schools": db.query(models.School).count(),
        "pending": sum(1 for a in apps if a.status == "pending_review"),
        "under_review": sum(1 for a in apps if a.status == "under_review"),
        "approved": sum(1 for a in apps if a.status == "approved"),
        "rejected": sum(1 for a in apps if a.status == "rejected"),
        "recent": [{"id": a.id, "ref": a.application_reference, "status": a.status} for a in apps[-5:]],
    }


# GET /admin/applications: Lists school applications for authorized platform reviewers.
@app.get("/admin/applications")
def admin_list_applications(status: Optional[str] = None, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if not _is_platform_admin(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required")
    q = db.query(models.SchoolApplication)
    if status:
        q = q.filter(models.SchoolApplication.status == status)
    apps = q.all()
    return [{"id": a.id, "reference": a.application_reference, "status": a.status, "school_id": a.school_id, "school_name": a.school.name if a.school else "School", "applicant": a.applicant_user_id, "applicant_name": f"{a.applicant.first_name} {a.applicant.last_name}" if a.applicant else "Applicant", "applicant_email": a.applicant.email if a.applicant else "", "submitted_at": a.submitted_at} for a in apps]


# GET /admin/applications/{app_id}: Returns reviewer-safe school, applicant, document, and history details.
@app.get("/admin/applications/{app_id}")
def admin_get_application(app_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if not _is_platform_admin(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required")
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec:
        raise HTTPException(status_code=404, detail="Not found")
    docs = db.query(models.ApplicationDocument).filter(models.ApplicationDocument.application_id == app_id).all()
    reviews = db.query(models.ApplicationReview).filter(models.ApplicationReview.application_id == app_id).order_by(models.ApplicationReview.reviewed_at.desc()).all()
    location = app_rec.school.locations[0] if app_rec.school and app_rec.school.locations else None
    return {
        "id": app_rec.id,
        "reference": app_rec.application_reference,
        "status": app_rec.status,
        "submitted_at": app_rec.submitted_at,
        "applicant_user_id": app_rec.applicant_user_id,
        "applicant_name": f"{app_rec.applicant.first_name} {app_rec.applicant.last_name}" if app_rec.applicant else "Applicant",
        "applicant_email": app_rec.applicant.email if app_rec.applicant else "",
        "applicant_position": app_rec.applicant_position,
        "relationship": app_rec.relationship_to_school,
        "school": {"name": app_rec.school.name, "school_type": app_rec.school.school_type, "ownership_type": app_rec.school.ownership_type, "registration_number": app_rec.school.registration_number, "school_email": app_rec.school.school_email, "school_phone": app_rec.school.school_phone, "website": app_rec.school.website} if app_rec.school else {},
        "location": {"country": location.country, "state": location.state, "lga": location.lga, "city": location.city, "address": location.address} if location else {},
        "documents": [{"id": d.id, "name": d.file_name, "document_type": d.document_type, "size": d.file_size, "url": f"/applications/{app_id}/documents/{d.id}"} for d in docs],
        "reviews": [{"id": r.id, "reviewer": r.reviewer_id, "action": r.action, "internal_notes": r.internal_notes, "message": r.message_to_applicant, "at": r.reviewed_at} for r in reviews],
    }

class ReviewAction(BaseModel):
    action: str
    internal_notes: Optional[str] = None
    message_to_applicant: Optional[str] = None
    rejection_reason: Optional[str] = None


# POST /admin/applications/{app_id}/review: Records a platform review decision on a school application.
@app.post("/admin/applications/{app_id}/review")
def review_application(app_id: str, payload: ReviewAction, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if not _is_platform_admin(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required")
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec:
        raise HTTPException(status_code=404, detail="Not found")
    if app_rec.applicant_user_id == current_user.id:
        raise HTTPException(status_code=403, detail="Cannot review your own application")
    if payload.action == "approve":
        app_rec.status = "approved"
        school = db.query(models.School).filter(models.School.id == app_rec.school_id).first()
        if school:
            school.status = "approved"
            role = db.query(models.Role).filter(
                models.Role.name == "school_admin",
                models.Role.school_id == school.id,
            ).first()
            if not role:
                role = models.Role(name="school_admin", school_id=school.id)
                db.add(role)
                db.flush()
            membership = db.query(models.SchoolMembership).filter(
                models.SchoolMembership.user_id == app_rec.applicant_user_id,
                models.SchoolMembership.school_id == school.id,
            ).first()
            if not membership:
                membership = models.SchoolMembership(
                    user_id=app_rec.applicant_user_id,
                    school_id=school.id,
                    role_id=role.id,
                    is_active=True,
                    joined_at=datetime.utcnow(),
                )
                db.add(membership)
            else:
                membership.role_id = role.id
                membership.is_active = True
                membership.joined_at = membership.joined_at or datetime.utcnow()
    elif payload.action == "reject":
        app_rec.status = "rejected"
        app_rec.rejection_reason = payload.rejection_reason
    elif payload.action == "request_changes":
        app_rec.status = "changes_requested"
    else:
        raise HTTPException(status_code=400, detail="Invalid action")
    app_rec.reviewed_at = datetime.utcnow()
    review = models.ApplicationReview(
        application_id=app_rec.id,
        reviewer_id=current_user.id,
        action=payload.action,
        internal_notes=payload.internal_notes,
        message_to_applicant=payload.message_to_applicant,
    )
    db.add(review)
    notif = models.Notification(user_id=app_rec.applicant_user_id, title="Application " + app_rec.status, message=payload.message_to_applicant or app_rec.status, type="school_update")
    db.add(notif)
    db.commit()
    return {"message": "Review recorded", "status": app_rec.status}
# Returns the review records for a school application.
def get_reviews(app_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec or app_rec.applicant_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Application not found")
    reviews = db.query(models.ApplicationReview).filter(models.ApplicationReview.application_id == app_id).all()
    return [{"action": r.action, "message": r.message_to_applicant, "reviewed_at": r.reviewed_at} for r in reviews]


# ---------- Phase 4: Application Tracking Portal ----------
# (tracking handled via GET /applications/{id} + /reviews above; frontend below)
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec or app_rec.applicant_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Application not found")
    return {
        "id": app_rec.id,
        "reference": app_rec.application_reference,
        "status": app_rec.status,
        "school_id": app_rec.school_id,
        "submitted_at": app_rec.submitted_at,
    }


# GET /applications: Lists applications.
@app.get("/applications")
def list_applications(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    apps = db.query(models.SchoolApplication).filter(models.SchoolApplication.applicant_user_id == current_user.id).all()
    return [{"id": a.id, "reference": a.application_reference, "status": a.status} for a in apps]
