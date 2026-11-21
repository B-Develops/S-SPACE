from fastapi import FastAPI, Depends, HTTPException, status, Response, Cookie, Body
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text, func, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, date
from typing import Optional, List
import hashlib
import secrets
import uuid as _uuid
import models, schemas, auth
from database import get_db, engine

models.Base.metadata.create_all(bind=engine)
if "role" not in {column["name"] for column in inspect(engine).get_columns("users")}:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(20)"))

app = FastAPI(title="School App MVP")

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

security = HTTPBearer(auto_error=False)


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


@app.get("/")
def root():
    return {"message": "School App API"}


# ---------- Phase 2: Authentication ----------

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
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    print(f"[EMAIL] Verification token for {user.email}: {token}")

    access_token, refresh_token = auth.create_tokens(user.id, user.role)
    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=60*60, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=60*60*24*7, path="/")

    return {"user": {"id": user.id, "first_name": user.first_name, "last_name": user.last_name, "name": f"{user.first_name} {user.last_name}", "email": user.email, "role": user.role}, "access_token": access_token, "refresh_token": refresh_token}


@app.post("/auth/verify-email", response_model=schemas.MessageResponse)
def verify_email(data: schemas.EmailVerify, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email_verification_token == data.token).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    user.email_verified = True
    user.email_verification_token = None
    db.commit()
    return {"message": "Email verified successfully."}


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

    return {"user": {"id": user.id, "first_name": user.first_name, "last_name": user.last_name, "name": f"{user.first_name} {user.last_name}", "email": user.email, "role": user.role}, "access_token": access_token, "refresh_token": refresh_token}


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


@app.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(key="access_token", path="/")
    response.delete_cookie(key="refresh_token", path="/")
    return {"message": "Logged out successfully"}


@app.post("/auth/forgot-password", response_model=schemas.MessageResponse)
def forgot_password(data: schemas.ForgotPassword, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == data.email).first()
    if user:
        token = secrets.token_urlsafe(32)
        user.password_reset_token = token
        user.password_reset_expires = datetime.utcnow() + timedelta(hours=1)
        db.commit()
        print(f"[EMAIL] Password reset token for {user.email}: {token}")
    return {"message": "If the email exists, a reset link has been sent."}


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


@app.get("/auth/me", response_model=schemas.UserResponse)
def me(current_user=Depends(get_current_user)):
    return current_user


from pydantic import BaseModel
from datetime import datetime, timedelta


def _gen_ref():
    return "APP-" + _uuid.uuid4().hex[:8].upper()


# ---------- Phase 3: School Registration Wizard ----------

@app.post("/applications", response_model=schemas.ApplicationResponse)
def create_application(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if current_user.role and current_user.role != "school":
        raise HTTPException(status_code=403, detail="Only school administrator accounts can start a school application")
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
    }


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


@app.post("/applications/{app_id}/documents")
def upload_document(app_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec or app_rec.applicant_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Application not found")
    # Mock upload: record a placeholder document
    doc = models.ApplicationDocument(application_id=app_rec.id, document_type="verification", file_name="doc.pdf", file_url="/uploads/doc.pdf")
    db.add(doc)
    db.commit()
    return {"message": "Document recorded", "document_id": doc.id}


@app.post("/applications/{app_id}/submit", response_model=schemas.ApplicationResponse)
def submit_application(app_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec or app_rec.applicant_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Application not found")
    if app_rec.status not in ("draft", "changes_requested"):
        raise HTTPException(status_code=400, detail="Application already submitted")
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


def _student_application_response(application):
    return {
        "id": application.id,
        "first_name": application.first_name,
        "last_name": application.last_name,
        "email": application.email,
        "phone": application.phone,
        "status": application.status,
        "submitted_at": application.submitted_at,
        "requested_class": (
            {"id": application.requested_class.id, "name": application.requested_class.name}
            if application.requested_class else None
        ),
    }


def _new_student_application(payload, school, db: Session):
    email = str(payload.email).strip().lower()
    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()
    if not first_name or not last_name:
        raise HTTPException(status_code=422, detail="Student names cannot be blank")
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
        requested_class_id=requested_class_id,
        status="pending",
    )
    db.add(application)
    return application


@app.get("/students/classes")
def list_student_classes(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    classes = db.query(models.Class).filter(
        models.Class.school_id == school.id
    ).order_by(models.Class.name).all()
    return [{"id": item.id, "name": item.name} for item in classes]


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


@app.get("/students/pending")
def list_pending_students(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    applications = db.query(models.StudentEnrollment).filter(
        models.StudentEnrollment.school_id == school.id,
        models.StudentEnrollment.status == "pending",
    ).order_by(models.StudentEnrollment.submitted_at.desc()).all()
    return [_student_application_response(application) for application in applications]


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
    if db.query(models.User).filter(func.lower(models.User.email) == application.email.lower()).first():
        raise HTTPException(status_code=409, detail="An account already uses this email")
    if db.query(models.StudentEnrollment).filter(
        func.lower(models.StudentEnrollment.email) == application.email.lower(),
        models.StudentEnrollment.id != application.id,
        models.StudentEnrollment.status.in_(("pending", "approved")),
    ).first():
        raise HTTPException(status_code=409, detail="Another active enrollment uses this email")

    activation_token = secrets.token_urlsafe(32)
    try:
        user = models.User(
            first_name=application.first_name,
            last_name=application.last_name,
            email=application.email,
            phone=application.phone,
            role="student",
            password_hash=auth.hash_password(secrets.token_urlsafe(48)),
            email_verified=False,
            password_reset_token=activation_token,
            password_reset_expires=datetime.utcnow() + timedelta(hours=24),
        )
        role = db.query(models.Role).filter(
            models.Role.name == "student",
            models.Role.school_id == school.id,
        ).first()
        if not role:
            role = models.Role(name="student", school_id=school.id)
            db.add(role)
            db.flush()
        db.add(user)
        db.flush()
        db.add(models.SchoolMembership(
            user_id=user.id,
            school_id=school.id,
            role_id=role.id,
            is_active=True,
            joined_at=datetime.utcnow(),
        ))
        application.status = "approved"
        application.assigned_class_id = assigned_class.id
        application.user_id = user.id
        application.reviewed_at = datetime.utcnow()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The enrollment could not be approved")
    return {
        "id": application.id,
        "status": application.status,
        "class_id": assigned_class.id,
        "class_name": assigned_class.name,
        "activation_token": activation_token,
        "activation_expires_at": user.password_reset_expires,
    }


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


def _required_school_level_types(school_type: str):
    if school_type == "primary":
        return ("primary",)
    if school_type == "secondary":
        return ("secondary",)
    if school_type == "both":
        return ("primary", "secondary")
    return ()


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


def _set_current_academic_session(session, school, db: Session):
    db.query(models.AcademicSession).filter(
        models.AcademicSession.school_id == school.id,
        models.AcademicSession.id != session.id,
    ).update({models.AcademicSession.is_current: False}, synchronize_session=False)
    session.is_current = True


def _set_current_academic_term(term, db: Session):
    db.query(models.AcademicTerm).filter(
        models.AcademicTerm.school_id == term.school_id,
        models.AcademicTerm.session_id == term.session_id,
        models.AcademicTerm.id != term.id,
    ).update({models.AcademicTerm.is_current: False}, synchronize_session=False)
    term.is_current = True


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
        max_score=payload.max_score,
        created_by=current_user.id,
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)
    return {"id": assessment.id, "title": assessment.title, "max_score": assessment.max_score}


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


@app.post("/schools/me/timetable", status_code=201)
def create_school_timetable_entry(
    payload: schemas.TimetableEntryWrite,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    return _timetable_entry_response(_save_timetable_entry(school, None, payload, db))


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


def _legacy_academic_school(current_user, db: Session, school_id: str):
    return _school_admin_membership(current_user, db, school_id).school


@app.post("/academic/sessions")
def create_session(name: str, school_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _legacy_academic_school(current_user, db, school_id)
    s = models.AcademicSession(school_id=school_id, name=name, is_current=True)
    db.add(s)
    _update_school_setup_status(school, db)
    db.commit()
    db.refresh(s)
    return {"id": s.id, "name": s.name}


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


@app.post("/academic/subjects")
def create_subject(name: str, school_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _legacy_academic_school(current_user, db, school_id)
    s = models.Subject(school_id=school_id, name=name)
    db.add(s)
    _update_school_setup_status(school, db)
    db.commit()
    db.refresh(s)
    return {"id": s.id, "name": s.name}


def _teacher_invitation_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _is_teacher_invitation_digest(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)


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


@app.post("/staff/invite", status_code=201)
def invite_staff(
    payload: schemas.StaffInvitationCreate,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    school = _school_admin_membership(current_user, db).school
    email = str(payload.email).strip().lower()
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


@app.get("/staff/teachers")
def list_school_teachers(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    school = _school_admin_membership(current_user, db).school
    now = datetime.utcnow()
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
        } for user, membership in registered],
    }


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


@app.post("/staff/invitations/preview")
def preview_staff_invitation(payload: schemas.StaffInvitationPreview, db: Session = Depends(get_db)):
    invitation = _get_teacher_invitation(payload.token, db)
    return {
        "email": invitation.email,
        "school_name": invitation.school.name,
        "expires_at": invitation.expires_at,
    }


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
        db.add(models.SchoolMembership(
            user_id=user.id,
            school_id=invitation.school_id,
            role_id=invitation.role_id,
            is_active=True,
            invited_by=invitation.invited_by,
            joined_at=datetime.utcnow(),
        ))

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

@app.get("/notifications")
def get_notifications(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    notifs = db.query(models.Notification).filter(models.Notification.user_id == current_user.id).order_by(models.Notification.created_at.desc()).all()
    return [{"id": n.id, "title": n.title, "message": n.message, "is_read": n.is_read, "created_at": n.created_at} for n in notifs]


@app.post("/notifications/{nid}/read")
def mark_read(nid: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    n = db.query(models.Notification).filter(models.Notification.id == nid, models.Notification.user_id == current_user.id).first()
    if not n:
        raise HTTPException(status_code=404, detail="Not found")
    n.is_read = True
    db.commit()
    return {"message": "ok"}


@app.get("/plans")
def list_plans(db: Session = Depends(get_db)):
    plans = db.query(models.SubscriptionPlan).filter(models.SubscriptionPlan.is_active == True).all()
    return [{"id": p.id, "name": p.name, "description": p.description, "billing_cycle": p.billing_cycle, "price": p.price, "currency": p.currency, "max_students": p.max_students, "max_teachers": p.max_teachers} for p in plans]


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
    notif = models.Notification(user_id=current_user.id, title="Payment confirmed", message="Subscription activated")
    db.add(notif)
    db.commit()
    return {"message": "Payment verified", "status": "success"}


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

def _is_platform_admin(user, db):
    for pr in user.platform_roles:
        if pr.role and pr.role.name in ("super_admin", "verification_officer"):
            return True
    return False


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


@app.get("/admin/applications")
def admin_list_applications(status: Optional[str] = None, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if not _is_platform_admin(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required")
    q = db.query(models.SchoolApplication)
    if status:
        q = q.filter(models.SchoolApplication.status == status)
    apps = q.all()
    return [{"id": a.id, "reference": a.application_reference, "status": a.status, "school_id": a.school_id, "applicant": a.applicant_user_id} for a in apps]


@app.get("/admin/applications/{app_id}")
def admin_get_application(app_id: str, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    if not _is_platform_admin(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required")
    app_rec = db.query(models.SchoolApplication).filter(models.SchoolApplication.id == app_id).first()
    if not app_rec:
        raise HTTPException(status_code=404, detail="Not found")
    docs = db.query(models.ApplicationDocument).filter(models.ApplicationDocument.application_id == app_id).all()
    reviews = db.query(models.ApplicationReview).filter(models.ApplicationReview.application_id == app_id).all()
    return {
        "id": app_rec.id,
        "reference": app_rec.application_reference,
        "status": app_rec.status,
        "school_id": app_rec.school_id,
        "applicant_user_id": app_rec.applicant_user_id,
        "applicant_position": app_rec.applicant_position,
        "relationship": app_rec.relationship_to_school,
        "documents": [{"id": d.id, "name": d.file_name, "url": d.file_url} for d in docs],
        "reviews": [{"id": r.id, "reviewer": r.reviewer_id, "action": r.action, "internal_notes": r.internal_notes, "message": r.message_to_applicant, "at": r.reviewed_at} for r in reviews],
    }


class ReviewAction(BaseModel):
    action: str
    internal_notes: Optional[str] = None
    message_to_applicant: Optional[str] = None
    rejection_reason: Optional[str] = None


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
    notif = models.Notification(user_id=app_rec.applicant_user_id, title="Application " + app_rec.status, message=payload.message_to_applicant or app_rec.status)
    db.add(notif)
    db.commit()
    return {"message": "Review recorded", "status": app_rec.status}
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


@app.get("/applications")
def list_applications(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    apps = db.query(models.SchoolApplication).filter(models.SchoolApplication.applicant_user_id == current_user.id).all()
    return [{"id": a.id, "reference": a.application_reference, "status": a.status} for a in apps]
