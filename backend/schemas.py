"""
Pydantic schemas for request/response validation.
"""

from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List, Literal
from datetime import datetime, date, time


class UserRegister(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    phone: Optional[str] = None
    password: str = Field(..., min_length=8)
    confirm_password: str
    role: Literal["school", "teacher", "student"] = "student"


class UserLogin(BaseModel):
    email: str
    password: str


class EmailVerify(BaseModel):
    token: str


class ForgotPassword(BaseModel):
    email: EmailStr


class ResetPassword(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8)
    confirm_password: str


class UserResponse(BaseModel):
    id: str
    first_name: str
    last_name: str
    role: Optional[str] = None
    email: str
    phone: Optional[str] = None
    email_verified: bool
    created_at: datetime

    class Config:
        from_attributes = True


class TeacherProfileUpdate(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    phone: Optional[str] = Field(None, max_length=20)


class TeacherPasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)
    confirm_password: str = Field(..., min_length=8, max_length=72)


class TeacherNotificationPreferencesUpdate(BaseModel):
    in_app_notifications: bool
    assignment_notifications: bool
    announcement_notifications: bool
    timetable_change_notifications: bool
    school_update_notifications: bool


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"


class MessageResponse(BaseModel):
    message: str


# Legacy MVP schemas (kept for existing endpoints)
class UserCreate(BaseModel):
    name: str
    email: str
    password: str
    role: str
    class_id: Optional[int] = None


class ClassCreate(BaseModel):
    name: str
    subject: str
    grade: str


class ClassResponse(BaseModel):
    id: int
    name: str
    subject: str
    grade: str
    teacher_id: int
    created_at: datetime

    class Config:
        from_attributes = True


class LessonCreate(BaseModel):
    title: str
    description: Optional[str] = None
    content: Optional[str] = None
    video_url: Optional[str] = None
    class_id: int
    order_index: Optional[int] = 0


class LessonResponse(BaseModel):
    id: int
    title: str
    description: Optional[str] = None
    content: Optional[str] = None
    video_url: Optional[str] = None
    class_id: int
    teacher_id: int
    order_index: int
    created_at: datetime

    class Config:
        from_attributes = True


class AssignmentCreate(BaseModel):
    title: str
    description: Optional[str] = None
    class_id: int
    max_points: int = 100
    due_date: Optional[datetime] = None


class AssignmentResponse(BaseModel):
    id: int
    title: str
    description: Optional[str] = None
    class_id: int
    teacher_id: int
    max_points: int
    due_date: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class SubmissionCreate(BaseModel):
    answer: str


class SubmissionResponse(BaseModel):
    id: int
    assignment_id: int
    student_id: int
    answer: str
    score: Optional[float] = None
    graded_at: Optional[datetime] = None
    submitted_at: datetime

    class Config:
        from_attributes = True


class GradeSubmission(BaseModel):
    score: float


class ApplicationCreate(BaseModel):
    pass


class ApplicationUpdate(BaseModel):
    step: Optional[int] = None
    data: Optional[dict] = None


class SchoolProfileUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    school_type: Literal["primary", "secondary", "both"]
    ownership_type: Literal["private", "public"]
    registration_number: Optional[str] = None
    school_email: Optional[EmailStr] = None
    school_phone: Optional[str] = None
    website: Optional[str] = None
    country: str = Field(..., min_length=1, max_length=100)
    state: str = Field(..., min_length=1, max_length=100)
    lga: str = Field(..., min_length=1, max_length=100)
    city: str = Field(..., min_length=1, max_length=100)
    address: Optional[str] = None


class SchoolSetupItemCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    session_id: Optional[str] = None
    level_id: Optional[str] = None
    level_type: Optional[Literal["primary", "secondary"]] = None


class SchoolClassUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    level_id: Optional[str] = None


class SchoolSubjectWrite(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    code: Optional[str] = Field(None, max_length=20)
    class_ids: List[str] = Field(default_factory=list)


class ClassMaterialWrite(BaseModel):
    class_id: str = Field(..., min_length=1)
    subject_id: str = Field(..., min_length=1)
    kind: Literal["note", "homework"]
    title: str = Field(..., min_length=1, max_length=160)
    content: str = Field(..., min_length=1, max_length=10000)
    due_at: Optional[datetime] = None


class SchoolAcademicSessionWrite(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    is_current: bool = False


class SchoolAcademicTermWrite(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    is_current: bool = False


class AttendanceMark(BaseModel):
    student_id: str = Field(..., min_length=1)
    status: Literal["present", "absent", "late", "excused"]
    note: Optional[str] = Field(None, max_length=500)


class AttendanceBatchWrite(BaseModel):
    class_id: str = Field(..., min_length=1)
    attendance_date: date
    records: List[AttendanceMark]


class AssessmentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    class_id: str = Field(..., min_length=1)
    subject_id: str = Field(..., min_length=1)
    max_score: float = Field(..., gt=0, allow_inf_nan=False)
    topic: str = Field("", max_length=160)
    session_id: Optional[str] = None
    term_id: Optional[str] = None


class TeacherAssessmentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    subject_id: str = Field(..., min_length=1)
    topic: str = Field(..., min_length=1, max_length=160)
    max_score: float = Field(..., gt=0, allow_inf_nan=False)
    session_id: Optional[str] = None
    term_id: Optional[str] = None


class AssessmentScore(BaseModel):
    student_id: str = Field(..., min_length=1)
    score: float = Field(..., ge=0, allow_inf_nan=False)
    comment: Optional[str] = Field(None, max_length=500)


class AssessmentScoresWrite(BaseModel):
    records: List[AssessmentScore]


class TimetableEntryWrite(BaseModel):
    class_id: str = Field(..., min_length=1)
    subject_id: str = Field(..., min_length=1)
    teacher_id: str = Field(..., min_length=1)
    weekday: int = Field(..., ge=0, le=6)
    start_time: time
    end_time: time
    room: Optional[str] = Field(None, max_length=100)


class SchoolLevelTypeUpdate(BaseModel):
    level_type: Literal["primary", "secondary"]


class StudentApplicationCreate(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    phone: Optional[str] = Field(None, max_length=20)
    date_of_birth: Optional[date] = None
    note: Optional[str] = Field(None, max_length=1000)
    requested_class_id: Optional[str] = Field(None, max_length=100)


class StudentSelfApplicationCreate(BaseModel):
    school_id: str = Field(..., min_length=1, max_length=100)
    requested_class_id: Optional[str] = Field(None, max_length=100)
    date_of_birth: Optional[date] = None
    note: Optional[str] = Field(None, max_length=1000)


class StudentApplicationImport(BaseModel):
    students: List[StudentApplicationCreate]


class StudentEnrollmentApproval(BaseModel):
    class_id: str = Field(..., min_length=1)


class StaffInvitationCreate(BaseModel):
    email: EmailStr
    teacher_role: Literal["subject_teacher", "form_teacher"] = "subject_teacher"
    form_class_id: Optional[str] = None
    subject_ids: List[str] = Field(default_factory=list)


class StaffTeacherAssignmentWrite(BaseModel):
    teacher_role: Literal["subject_teacher", "form_teacher"]
    form_class_id: Optional[str] = None
    subject_ids: List[str] = Field(default_factory=list)


class StaffInvitationPreview(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)


class StaffInvitationAccept(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    first_name: Optional[str] = Field(None, min_length=1, max_length=100)
    last_name: Optional[str] = Field(None, min_length=1, max_length=100)
    password: Optional[str] = Field(None, min_length=12, max_length=72)
    confirm_password: Optional[str] = None


class ApplicationResponse(BaseModel):
    id: str
    application_reference: str
    status: str
    school_id: Optional[str] = None

    class Config:
        from_attributes = True
