# School App - Progress Documentation

## Project Overview
A mobile-first education platform for secondary schools with three user roles: School Administrators, Teachers, and Students.

## Phase 8, 9, 10: Onboarding, Academic Config, Staff & Students — COMPLETE

- Accepted school admin dashboard shows a live onboarding checklist with profile editing and controls for sessions, terms, levels, classes, and subjects.
- Dashboard navigation includes Overview, School setup, student/class/subject/session management, teacher invitations, attendance, assessment results, and timetable management.
- Level readiness is school-type-aware: primary and secondary schools require matching levels, while schools offering both require both. Existing levels are preserved and can be reclassified.
- Completing all applicable checklist items marks an accepted school operational; subscription state is tracked separately.
- Academic setup writes are scoped to the signed-in school administrator's accepted school.
- Onboarding checklist with progress % and operational flag.
- Academic endpoints: sessions, terms, levels, classes, subjects.
- School-scoped teacher invites and activation: one-time token digests expire after seven days; admins manually share the generated link; pending invites can be revoked.
- Pending means the invitation awaits activation. Registered means accepted with an active teacher membership. Existing accounts must authenticate as the invited email; new accounts are created by accepting the private token link.
- Teacher invitation UI is integrated into the school dashboard. Class and subject assignment and invitation email delivery are not included.
- Student applications and student management retain their existing approval and activation flow.
- Classes management is available in the school dashboard: admins can list classes by educational level, inspect registered rosters, add classes, edit class names/levels, and delete unreferenced classes. Classes linked to pending or registered student enrollment records cannot be deleted.
- Subjects management is available in the school dashboard: admins can add/edit/delete school subjects and assign them to classes. Subject records remain school-scoped, and deleting a subject removes its class assignments.
- Academic session management is available in the school dashboard: admins can add/edit/delete sessions and their terms, and select one current session plus one current term per session. Deleting a session also deletes its terms; deleting the current session or term selects a remaining replacement when available.
- Attendance management is available by class and date for approved students with active school memberships. Attendance status is batch-upserted as present, absent, late, or excused.
- Assessment results are available in the school dashboard: admins can create assessments for class-assigned subjects, enter/update registered-student scores, and delete an assessment with its scores. Scores cannot exceed the assessment maximum.
- Timetable management is available in the school dashboard: admins can add/edit/delete weekly class entries with assigned subjects and registered teachers. Overlaps for a class or teacher are rejected.
- Classes, subjects, sessions, and terms cannot be deleted while dependent academic records exist.
- Follow-up Classes feature: clicking a class should open its details, including its timetable and assigned teacher. Timetable records are available now, but this class-detail interaction is not implemented.
- RBAC roles created per school on demand.

## Phase 6 & 7: Notifications, Subscriptions & Payments — COMPLETE

- Notifications: list + mark read.
- Plans: list active plans (DB-driven, no hardcoded prices).
- Subscriptions: create pending after approval.
- Payments: init, verify (backend activates), webhook (idempotent).
- Statuses: pending/active; school.subscription_status updated.

## Phase 5: Super Admin Verification Dashboard — COMPLETE

- Backend: `/admin/stats`, `/admin/applications`, `/admin/applications/{id}`, `/admin/applications/{id}/review`.
- Review actions recorded with reviewer, action, internal notes, message; self-review prevented; internal notes admin-only.
- Notification created on review.

## Phase 4: Application Tracking Portal — COMPLETE

- Backend: `GET /applications/{id}/reviews` for admin messages; resubmit via existing submit endpoint.
- Frontend: `mobile/application-tracking.html` (status, timeline messages, resubmit).

## Phase 3: School Registration Wizard — COMPLETE

- Backend: `/applications` (create draft), `PUT /applications/{id}` (autosave per step), `/applications/{id}/documents` (upload), `/applications/{id}/submit` (pending_review), GET endpoints.
- Frontend: `mobile/school-wizard.html` (5-step wizard, progress bar, localStorage draft id, JWT auth).
- Status flow: draft -> pending_review.

## Phase 2: Authentication & Administrator Accounts — COMPLETE

- New auth endpoints: `/auth/register`, `/auth/verify-email`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/forgot-password`, `/auth/reset-password`, `/auth/me`.
- User model uses first_name/last_name/phone/email_verified + verification/reset tokens.
- Email delivery mocked (token printed to console) pending real SMTP integration.
- Legacy MVP endpoints removed (incompatible with new schema); to be rebuilt in later phases.

## Phase 1: Database Schema & Multi-Tenant Architecture — COMPLETE

- Implemented complete multi-tenant relational schema in `backend/models.py` (33 tables).
- Tables: users, platform_roles, platform_user_roles, schools, school_locations, school_memberships, school_applications, application_documents, application_reviews, roles, permissions, role_permissions, academic_sessions, academic_terms, educational_levels, classes, class_arms, subjects, class_subjects, attendance_records, assessments, student_assessment_results, timetable_entries, subscription_plans, plan_features, subscriptions, payments, invoices, invitations, notifications, audit_logs, school_settings.
- UUID primary keys, foreign keys, unique constraints, indexes, relationships.
- SQLite dev / PostgreSQL prod via database.py.

## Current Status: MVP Auth Flow Complete

### Completed Features

#### 1. Frontend Pages (5 pages)
- **Get Started** (`mobile/index.html`) - Splash screen with logo and Get Started button
- **Role Selection** (`mobile/role-selection.html`) - Three role cards: School, Teacher, Student
- **Login** (`mobile/login.html`) - Login form with API integration
- **Sign Up** (`mobile/signup.html`) - Registration form
- **Register School** (`mobile/register-school.html`) - School administrator registration

#### 2. Backend API (FastAPI)
- **Authentication**: JWT with httpOnly cookies, refresh tokens
- **Endpoints**:
  - `POST /auth/register` - User registration
  - `POST /auth/register-school` - School registration
  - `POST /auth/login` - Login with cookie-based sessions
  - `POST /auth/refresh` - Token refresh
  - `POST /auth/logout` - Clear cookies
  - `GET /lessons` - View lessons
  - `POST /lessons` - Create lesson (teacher/admin)
  - `GET /assignments` - View assignments
  - `POST /assignments` - Create assignment (teacher/admin)
  - `POST /assignments/{id}/submit` - Submit assignment
  - `GET /submissions` - View submissions
  - `PUT /submissions/{id}/grade` - Grade submission
  - `GET /leaderboard` - View leaderboard
  - `GET /users` - View all users (admin only)

#### 3. Database Models
- User (id, name, email, password_hash, role, class_id, total_points)
- School (id, name, school_type, address, city, state, phone, admin_id)
- Class (id, name, subject, grade, teacher_id, school_id)
- Lesson (id, title, description, content, video_url, class_id, teacher_id)
- Assignment (id, title, description, class_id, teacher_id, max_points, due_date)
- Submission (id, assignment_id, student_id, answer, score, graded_at)

#### 4. Security Features
- Password hashing (bcrypt)
- JWT tokens (1 hour access, 7 day refresh)
- httpOnly cookie storage
- CSRF protection (SameSite)
- SQL injection prevention (SQLAlchemy ORM)
- Role-based access control

## Technical Stack

### Backend
- Python 3.13
- FastAPI
- SQLAlchemy (ORM)
- SQLite (development) / PostgreSQL (production)
- bcrypt for password hashing
- Pydantic for validation

### Frontend
- HTML/CSS/JavaScript (no framework)
- Mobile-first responsive design
- Gradient background with modern UI
- Local storage for user preferences

## Test Accounts
- Student: student1@school.com / student123
- Teacher: teacher@school.com / teacher123
- Admin: admin@school.com / admin123

## How to Run

### Start Backend
```bash
cd backend
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

### Start Frontend
```bash
cd mobile
python -m http.server 8001
```

### Access
- Frontend: http://localhost:8001/index.html
- Backend API: http://localhost:8000/docs

## Next Steps (Scaling Roadmap)

### Immediate (after MVP validation)
- Student Dashboard with lessons and assignments
- Teacher Dashboard with class management
- Admin Dashboard with school analytics
- Lesson detail view
- Assignment submission interface
- Leaderboard display

### Phase 2
- Progress tracking and skill mastery
- Parent portal
- Video lesson integration
- Offline mode
- Push notifications

### Phase 3
- Native mobile app (React Native/Expo)
- LMS integration (Google Classroom, etc.)
- Advanced analytics
- White-label deployment
- Marketplace for teacher resources

## File Structure
```
S-SPACE (ledger)/
├── backend/
│   ├── main.py          # FastAPI app
│   ├── models.py        # Database models
│   ├── schemas.py       # Pydantic schemas
│   ├── auth.py          # Authentication utilities
│   ├── database.py      # Database connection
│   ├── seed.py          # Test data creator
│   └── requirements.txt # Dependencies
├── mobile/
│   ├── index.html       # Get Started page
│   ├── role-selection.html # Role selection
│   ├── login.html       # Login page
│   ├── signup.html      # Sign up page
│   └── register-school.html # School registration
└── docs/
    └── PROGRESS.md      # This file