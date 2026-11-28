"""
Phase 1: Multi-tenant database models for LMS School Registration System.
Uses SQLite for development (PostgreSQL for production).
"""

from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, Date, Time, Float, ForeignKey, Boolean, Enum, UniqueConstraint
from sqlalchemy.orm import relationship
from database import Base
import uuid


def generate_uuid():
    return str(uuid.uuid4())


# Identity and Authentication
class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=generate_uuid)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    role = Column(String(20), nullable=True, default="student")
    phone = Column(String(20), nullable=True)
    profile_picture_key = Column(String(255), nullable=True)
    email_verified = Column(Boolean, default=False)
    email_verification_token = Column(String(255), nullable=True)
    email_verification_expires = Column(DateTime, nullable=True)
    password_reset_token = Column(String(255), nullable=True)
    password_reset_expires = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)
    last_login = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    platform_roles = relationship("PlatformUserRole", back_populates="user", cascade="all, delete-orphan")
    school_memberships = relationship("SchoolMembership", back_populates="user", foreign_keys="SchoolMembership.user_id", cascade="all, delete-orphan")
    health_records = relationship("StudentHealthRecord", back_populates="student", foreign_keys="StudentHealthRecord.student_id", cascade="all, delete-orphan")


class PlatformRole(Base):
    __tablename__ = "platform_roles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user_roles = relationship("PlatformUserRole", back_populates="role", cascade="all, delete-orphan")


class PlatformUserRole(Base):
    __tablename__ = "platform_user_roles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    role_id = Column(Integer, ForeignKey("platform_roles.id"), nullable=False, index=True)
    assigned_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="platform_roles")
    role = relationship("PlatformRole", back_populates="user_roles")


# School Management
class School(Base):
    __tablename__ = "schools"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(200), nullable=False)
    school_type = Column(String(50), nullable=False)  # primary, secondary, both
    ownership_type = Column(String(20), nullable=False)  # private, public
    registration_number = Column(String(100), nullable=True)
    school_email = Column(String(255), nullable=True)
    school_phone = Column(String(20), nullable=True)
    website = Column(String(255), nullable=True)
    logo_url = Column(String(500), nullable=True)
    status = Column(String(20), default="pending")  # pending, active, suspended
    is_operational = Column(Boolean, default=False)
    subscription_status = Column(String(20), default="none")  # none, pending, trialing, active, past_due, suspended, cancelled, expired
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    members = relationship("SchoolMembership", back_populates="school", cascade="all, delete-orphan")
    locations = relationship("SchoolLocation", back_populates="school", cascade="all, delete-orphan")
    applications = relationship("SchoolApplication", back_populates="school", cascade="all, delete-orphan")
    sessions = relationship("AcademicSession", back_populates="school", cascade="all, delete-orphan")
    terms = relationship("AcademicTerm", back_populates="school", cascade="all, delete-orphan")
    levels = relationship("EducationalLevel", back_populates="school", cascade="all, delete-orphan")
    classes = relationship("Class", back_populates="school", cascade="all, delete-orphan")
    subjects = relationship("Subject", back_populates="school", cascade="all, delete-orphan")
    subscriptions = relationship("Subscription", back_populates="school", cascade="all, delete-orphan")
    settings = relationship("SchoolSetting", back_populates="school", cascade="all, delete-orphan")
    class_materials = relationship("ClassMaterial", back_populates="school", cascade="all, delete-orphan")


class SchoolLocation(Base):
    __tablename__ = "school_locations"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    country = Column(String(100), nullable=False)
    state = Column(String(100), nullable=False)
    lga = Column(String(100), nullable=False)
    city = Column(String(100), nullable=False)
    address = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School", back_populates="locations")


class SchoolMembership(Base):
    __tablename__ = "school_memberships"
    __table_args__ = (UniqueConstraint("user_id", "school_id", name="uq_user_school"),)

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    role_id = Column(String, ForeignKey("roles.id"), nullable=False, index=True)
    teacher_role = Column(String(30), nullable=True)
    form_class_id = Column(String, ForeignKey("classes.id"), nullable=True)
    subject_ids = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    invited_by = Column(String, ForeignKey("users.id"), nullable=True)
    invitation_token = Column(String(255), nullable=True)
    invitation_expires = Column(DateTime, nullable=True)
    joined_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="school_memberships", foreign_keys=[user_id])
    school = relationship("School", back_populates="members")
    role = relationship("Role", back_populates="memberships")


# Registration and Verification
class SchoolApplication(Base):
    __tablename__ = "school_applications"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=True, index=True)
    application_reference = Column(String(50), unique=True, nullable=False, index=True)
    applicant_user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    applicant_position = Column(String(100), nullable=True)
    relationship_to_school = Column(String(100), nullable=True)
    status = Column(String(20), default="pending_review")  # pending_review, under_review, changes_requested, approved, rejected
    submitted_at = Column(DateTime, default=datetime.utcnow)
    reviewed_at = Column(DateTime, nullable=True)
    rejection_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    school = relationship("School", back_populates="applications")
    applicant = relationship("User", foreign_keys=[applicant_user_id])
    documents = relationship("ApplicationDocument", back_populates="application", cascade="all, delete-orphan")
    reviews = relationship("ApplicationReview", back_populates="application", cascade="all, delete-orphan")


class ApplicationDocument(Base):
    __tablename__ = "application_documents"

    id = Column(String, primary_key=True, default=generate_uuid)
    application_id = Column(String, ForeignKey("school_applications.id"), nullable=False, index=True)
    document_type = Column(String(50), nullable=False)
    file_name = Column(String(255), nullable=False)
    file_url = Column(String(500), nullable=False)
    file_size = Column(Integer, nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow)

    application = relationship("SchoolApplication", back_populates="documents")


class ApplicationReview(Base):
    __tablename__ = "application_reviews"

    id = Column(String, primary_key=True, default=generate_uuid)
    application_id = Column(String, ForeignKey("school_applications.id"), nullable=False, index=True)
    reviewer_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    action = Column(String(30), nullable=False)  # approve, reject, request_changes, note
    internal_notes = Column(Text, nullable=True)
    message_to_applicant = Column(Text, nullable=True)
    reviewed_at = Column(DateTime, default=datetime.utcnow)

    application = relationship("SchoolApplication", back_populates="reviews")
    reviewer = relationship("User", foreign_keys=[reviewer_id])


# Authorization
class Role(Base):
    __tablename__ = "roles"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(50), nullable=False)
    description = Column(Text, nullable=True)
    school_id = Column(String, ForeignKey("schools.id"), nullable=True, index=True)  # null = platform-level template
    created_at = Column(DateTime, default=datetime.utcnow)

    permissions = relationship("RolePermission", back_populates="role", cascade="all, delete-orphan")
    memberships = relationship("SchoolMembership", back_populates="role")


class Permission(Base):
    __tablename__ = "permissions"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(100), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    roles = relationship("RolePermission", back_populates="permission")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = (UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),)

    id = Column(String, primary_key=True, default=generate_uuid)
    role_id = Column(String, ForeignKey("roles.id"), nullable=False, index=True)
    permission_id = Column(String, ForeignKey("permissions.id"), nullable=False, index=True)
    granted_at = Column(DateTime, default=datetime.utcnow)

    role = relationship("Role", back_populates="permissions")
    permission = relationship("Permission", back_populates="roles")


# Academic Management
class AcademicSession(Base):
    __tablename__ = "academic_sessions"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    name = Column(String(50), nullable=False)  # e.g. 2025/2026
    start_date = Column(DateTime, nullable=True)
    end_date = Column(DateTime, nullable=True)
    is_current = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School", back_populates="sessions")
    terms = relationship("AcademicTerm", back_populates="session", cascade="all, delete-orphan")


class AcademicTerm(Base):
    __tablename__ = "academic_terms"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    session_id = Column(String, ForeignKey("academic_sessions.id"), nullable=False, index=True)
    name = Column(String(50), nullable=False)  # e.g. First Term
    start_date = Column(DateTime, nullable=True)
    end_date = Column(DateTime, nullable=True)
    is_current = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School", back_populates="terms")
    session = relationship("AcademicSession", back_populates="terms")


class EducationalLevel(Base):
    __tablename__ = "educational_levels"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    name = Column(String(50), nullable=False)  # e.g. Primary 1, JSS 1
    level_type = Column(String(20), nullable=True)  # primary, secondary
    order_index = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School", back_populates="levels")
    classes = relationship("Class", back_populates="level", cascade="all, delete-orphan")


class Class(Base):
    __tablename__ = "classes"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    level_id = Column(String, ForeignKey("educational_levels.id"), nullable=True, index=True)
    name = Column(String(100), nullable=False)
    grade = Column(String(20), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School", back_populates="classes")
    level = relationship("EducationalLevel", back_populates="classes")
    arms = relationship("ClassArm", back_populates="school_class", cascade="all, delete-orphan")
    subjects = relationship("ClassSubject", back_populates="school_class", cascade="all, delete-orphan")
    materials = relationship("ClassMaterial", back_populates="school_class", cascade="all, delete-orphan")


class StudentEnrollment(Base):
    __tablename__ = "student_enrollments"
    __table_args__ = (UniqueConstraint("email", name="uq_student_enrollment_email"),)

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    phone = Column(String(20), nullable=True)
    date_of_birth = Column(Date, nullable=True)
    note = Column(Text, nullable=True)
    requested_class_id = Column(String, ForeignKey("classes.id"), nullable=True)
    assigned_class_id = Column(String, ForeignKey("classes.id"), nullable=True, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=True, unique=True, index=True)
    status = Column(String(20), nullable=False, default="pending", index=True)
    submitted_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    reviewed_at = Column(DateTime, nullable=True)

    school = relationship("School")
    requested_class = relationship("Class", foreign_keys=[requested_class_id])
    assigned_class = relationship("Class", foreign_keys=[assigned_class_id])
    user = relationship("User")


class StudentHealthRecord(Base):
    """School-scoped student health and support information."""
    __tablename__ = "student_health_records"

    id = Column(String, primary_key=True, default=generate_uuid)
    student_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    condition = Column(String(200), nullable=True)
    notes = Column(Text, nullable=True)
    accommodations = Column(Text, nullable=True)
    recorded_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    student = relationship("User", back_populates="health_records", foreign_keys=[student_id])
    school = relationship("School")
    recorder = relationship("User", foreign_keys=[recorded_by])


class ClassArm(Base):
    __tablename__ = "class_arms"

    id = Column(String, primary_key=True, default=generate_uuid)
    class_id = Column(String, ForeignKey("classes.id"), nullable=False, index=True)
    name = Column(String(20), nullable=False)  # e.g. A, B
    created_at = Column(DateTime, default=datetime.utcnow)

    school_class = relationship("Class", back_populates="arms")


class Subject(Base):
    __tablename__ = "subjects"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    code = Column(String(20), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School", back_populates="subjects")
    class_links = relationship("ClassSubject", back_populates="subject", cascade="all, delete-orphan")
    materials = relationship("ClassMaterial", back_populates="subject", cascade="all, delete-orphan")


class ClassSubject(Base):
    __tablename__ = "class_subjects"
    __table_args__ = (UniqueConstraint("class_id", "subject_id", name="uq_class_subject"),)

    id = Column(String, primary_key=True, default=generate_uuid)
    class_id = Column(String, ForeignKey("classes.id"), nullable=False, index=True)
    subject_id = Column(String, ForeignKey("subjects.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    school_class = relationship("Class", back_populates="subjects")
    subject = relationship("Subject", back_populates="class_links")


class ClassMaterial(Base):
    __tablename__ = "class_materials"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    class_id = Column(String, ForeignKey("classes.id"), nullable=False, index=True)
    subject_id = Column(String, ForeignKey("subjects.id"), nullable=False, index=True)
    kind = Column(String(20), nullable=False, index=True)  # note or homework
    title = Column(String(160), nullable=False)
    topic = Column(String(160), nullable=True, index=True)
    content = Column(Text, nullable=False, default="")
    file_name = Column(String(255), nullable=True)
    file_path = Column(Text, nullable=True)
    storage_key = Column(String(255), nullable=True, unique=True)
    due_at = Column(DateTime, nullable=True)
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    school = relationship("School", back_populates="class_materials")
    school_class = relationship("Class", back_populates="materials")
    subject = relationship("Subject", back_populates="materials")
    author = relationship("User")


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint(
            "school_id", "class_id", "student_id", "attendance_date",
            name="uq_attendance_school_class_student_date",
        ),
    )

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    class_id = Column(String, ForeignKey("classes.id"), nullable=False, index=True)
    student_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    attendance_date = Column(Date, nullable=False, index=True)
    status = Column(String(20), nullable=False)
    note = Column(Text, nullable=True)
    marked_by = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class Assessment(Base):
    __tablename__ = "assessments"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    class_id = Column(String, ForeignKey("classes.id"), nullable=False, index=True)
    subject_id = Column(String, ForeignKey("subjects.id"), nullable=False, index=True)
    session_id = Column(String, ForeignKey("academic_sessions.id"), nullable=True, index=True)
    term_id = Column(String, ForeignKey("academic_terms.id"), nullable=True, index=True)
    title = Column(String(150), nullable=False)
    topic = Column(String(160), nullable=True, index=True)
    max_score = Column(Float, nullable=False)
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    school_class = relationship("Class")
    subject = relationship("Subject")
    session = relationship("AcademicSession")
    term = relationship("AcademicTerm")
    results = relationship("StudentAssessmentResult", back_populates="assessment", cascade="all, delete-orphan")


class StudentAssessmentResult(Base):
    __tablename__ = "student_assessment_results"
    __table_args__ = (
        UniqueConstraint("assessment_id", "student_id", name="uq_assessment_student_result"),
    )

    id = Column(String, primary_key=True, default=generate_uuid)
    assessment_id = Column(String, ForeignKey("assessments.id"), nullable=False, index=True)
    student_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    score = Column(Float, nullable=False)
    comment = Column(Text, nullable=True)
    graded_by = Column(String, ForeignKey("users.id"), nullable=False)
    graded_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    assessment = relationship("Assessment", back_populates="results")


class TimetableEntry(Base):
    __tablename__ = "timetable_entries"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    class_id = Column(String, ForeignKey("classes.id"), nullable=False, index=True)
    subject_id = Column(String, ForeignKey("subjects.id"), nullable=False, index=True)
    teacher_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    weekday = Column(Integer, nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    room = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    school_class = relationship("Class")
    subject = relationship("Subject")
    teacher = relationship("User", foreign_keys=[teacher_id])


# Subscription and Payments
class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    billing_cycle = Column(String(20), nullable=False)  # monthly, annual
    price = Column(Integer, nullable=False)  # in minor units
    currency = Column(String(10), default="NGN")
    max_students = Column(Integer, nullable=True)
    max_teachers = Column(Integer, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    features = relationship("PlanFeature", back_populates="plan", cascade="all, delete-orphan")
    subscriptions = relationship("Subscription", back_populates="plan")


class PlanFeature(Base):
    __tablename__ = "plan_features"

    id = Column(String, primary_key=True, default=generate_uuid)
    plan_id = Column(String, ForeignKey("subscription_plans.id"), nullable=False, index=True)
    feature_key = Column(String(100), nullable=False)
    feature_value = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    plan = relationship("SubscriptionPlan", back_populates="features")


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    plan_id = Column(String, ForeignKey("subscription_plans.id"), nullable=False, index=True)
    status = Column(String(20), default="pending")  # pending, trialing, active, past_due, suspended, cancelled, expired
    start_date = Column(DateTime, nullable=True)
    end_date = Column(DateTime, nullable=True)
    trial_end = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    school = relationship("School", back_populates="subscriptions")
    plan = relationship("SubscriptionPlan", back_populates="subscriptions")
    payments = relationship("Payment", back_populates="subscription", cascade="all, delete-orphan")
    invoices = relationship("Invoice", back_populates="subscription", cascade="all, delete-orphan")


class Payment(Base):
    __tablename__ = "payments"

    id = Column(String, primary_key=True, default=generate_uuid)
    subscription_id = Column(String, ForeignKey("subscriptions.id"), nullable=False, index=True)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    amount = Column(Integer, nullable=False)
    currency = Column(String(10), default="NGN")
    provider = Column(String(30), nullable=True)  # paystack, flutterwave
    provider_reference = Column(String(255), nullable=True, index=True)
    status = Column(String(20), default="pending")  # pending, success, failed
    idempotency_key = Column(String(255), unique=True, nullable=True, index=True)
    paid_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    subscription = relationship("Subscription", back_populates="payments")


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(String, primary_key=True, default=generate_uuid)
    subscription_id = Column(String, ForeignKey("subscriptions.id"), nullable=False, index=True)
    invoice_number = Column(String(50), unique=True, nullable=False, index=True)
    amount = Column(Integer, nullable=False)
    currency = Column(String(10), default="NGN")
    status = Column(String(20), default="issued")  # issued, paid, void
    issued_at = Column(DateTime, default=datetime.utcnow)
    due_date = Column(DateTime, nullable=True)
    paid_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    subscription = relationship("Subscription", back_populates="invoices")


# Additional Management
class Invitation(Base):
    __tablename__ = "invitations"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, index=True)
    email = Column(String(255), nullable=False, index=True)
    role_id = Column(String, ForeignKey("roles.id"), nullable=False, index=True)
    teacher_role = Column(String(30), nullable=True)
    form_class_id = Column(String, ForeignKey("classes.id"), nullable=True)
    subject_ids = Column(Text, nullable=True)
    invited_by = Column(String, ForeignKey("users.id"), nullable=False)
    token = Column(String(255), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)
    accepted_at = Column(DateTime, nullable=True)
    status = Column(String(20), default="pending")  # pending, accepted, expired, revoked
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School")
    role = relationship("Role")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    school_id = Column(String, ForeignKey("schools.id"), nullable=True, index=True)
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    type = Column(String(50), nullable=True)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User")


class UserNotificationPreference(Base):
    __tablename__ = "user_notification_preferences"

    user_id = Column(String, ForeignKey("users.id"), primary_key=True)
    in_app_notifications = Column(Boolean, nullable=False, default=True)
    assignment_notifications = Column(Boolean, nullable=False, default=True)
    announcement_notifications = Column(Boolean, nullable=False, default=True)
    timetable_change_notifications = Column(Boolean, nullable=False, default=True)
    school_update_notifications = Column(Boolean, nullable=False, default=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    user = relationship("User")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=True, index=True)
    school_id = Column(String, ForeignKey("schools.id"), nullable=True, index=True)
    action = Column(String(100), nullable=False, index=True)
    resource_type = Column(String(50), nullable=True)
    resource_id = Column(String(100), nullable=True)
    details = Column(Text, nullable=True)
    ip_address = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    user = relationship("User")


class SchoolSetting(Base):
    __tablename__ = "school_settings"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False, unique=True, index=True)
    theme = Column(String(20), default="light")
    timezone = Column(String(50), default="Africa/Lagos")
    language = Column(String(10), default="en")
    onboarding_progress = Column(Integer, default=0)
    settings_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    school = relationship("School", back_populates="settings")
