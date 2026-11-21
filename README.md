# School App MVP

A minimal working education platform for secondary schools.

## Features
- Student, Teacher, Admin roles
- JWT authentication
- View lessons
- Create & submit assignments
- Auto-grading + point system
- Class leaderboard

## Quick Start

### 1. Install dependencies
```bash
cd backend
pip install -r requirements.txt
```

### 2. Seed test data
```bash
python seed.py
```

### Accepted school administrator demo
From the `backend` directory, seed a reusable accepted-school account:
```bash
python seed_accepted_school.py
```

Sign in at `http://localhost:5500/login.html` with:
- Email: `maplegrove.admin.demo@example.com`
- Password: `MapleGroveDemo2026!`
- School: Maple Grove Demo Academy

This local demo account opens the accepted-school dashboard. It is for development only.
Use **Set up** beside each checklist item to complete the school profile and academic structure. Level readiness follows the selected school type: primary schools require primary levels, secondary schools require secondary levels, and schools offering both require at least one of each. Existing levels are preserved when the school type changes; untyped or out-of-scope levels can be reclassified from the level setup editor. When all applicable checklist items are complete, the dashboard marks the accepted school operational; subscription state is tracked separately.

### 3. Start backend
```bash
uvicorn main:app --reload
```

Backend runs at: http://localhost:8000

### 4. Test the web app
Open `mobile/index.html` in your browser (or run a simple HTTP server):
```bash
cd mobile
python -m http.server 5500
```
Then visit: http://localhost:5500/index.html

Keep the backend running separately on port 8000. The onboarding pages call the API at `http://localhost:8000`.

## Test Accounts
- Admin: admin@school.com / admin123
- Teacher: teacher@school.com / teacher123
- Student: student1@school.com / student123

## API Endpoints
- POST /auth/register - Create user
- POST /auth/login - Login
- GET /lessons - View lessons
- POST /lessons - Create lesson (teacher/admin)
- GET /assignments - View assignments
- POST /assignments - Create assignment (teacher/admin)
- POST /assignments/{id}/submit - Submit assignment
- GET /submissions - View submissions
- PUT /submissions/{id}/grade - Grade submission (teacher/admin)
- GET /leaderboard - View leaderboard
- GET /users - View all users (admin only)
- GET /schools/me - View the signed-in school administrator's accepted school and setup progress
- PUT /schools/me/profile - Update accepted school details and location
- POST /schools/me/setup/{section} - Add an academic session, term, level, class, or subject (a level type matching the school type is required)
- PUT /schools/me/classes/{class_id} - Update a school class name and optional educational level
- DELETE /schools/me/classes/{class_id} - Delete a class only when no student enrollment references it
- POST /schools/me/subjects - Create a subject with optional class assignments
- PUT /schools/me/subjects/{subject_id} - Update a subject and replace its class assignments
- DELETE /schools/me/subjects/{subject_id} - Delete a subject and its class assignments
- POST /schools/me/sessions - Create an academic session
- PUT /schools/me/sessions/{session_id} - Update a session and optionally make it current
- DELETE /schools/me/sessions/{session_id} - Delete a session and its terms
- POST /schools/me/sessions/{session_id}/terms - Create a term in a session
- PUT /schools/me/terms/{term_id} - Update a term and optionally make it current in its session
- DELETE /schools/me/terms/{term_id} - Delete a term
- GET /schools/me/attendance?class_id={id}&attendance_date={yyyy-mm-dd} - List registered students and their attendance for a class/date
- PUT /schools/me/attendance - Batch upsert present, absent, late, or excused attendance
- GET /schools/me/assessments - List assessments and saved student scores
- POST /schools/me/assessments - Create an assessment for a subject assigned to a class
- PUT /schools/me/assessments/{assessment_id}/scores - Save student scores up to the assessment maximum
- DELETE /schools/me/assessments/{assessment_id} - Delete an assessment and its scores
- GET /schools/me/timetable - List class timetable entries
- POST /schools/me/timetable - Add a class, subject, teacher, day, and time entry
- PUT /schools/me/timetable/{entry_id} - Update a timetable entry
- DELETE /schools/me/timetable/{entry_id} - Delete a timetable entry
- PUT /schools/me/setup/levels/{level_id} - Classify an existing level within the school's selected type
- POST /staff/invite - Create a seven-day, school-scoped teacher invitation (no email is sent; the admin shares the returned link manually)
- GET /staff/teachers - List pending teacher invitations and registered teachers for the signed-in school
- POST /staff/invitations/{invitation_id}/rotate - Rotate a pending teacher invitation's token and expiry; the previous link is invalidated and the fresh link is returned once
- POST /staff/invitations/{invitation_id}/revoke - Revoke a pending teacher invitation
- POST /staff/invitations/preview - Validate a teacher invitation before acceptance (token sent in the request body)
- POST /staff/invitations/accept - Create or activate the invited teacher's membership

Teacher invitation tokens are stored as SHA-256 digests and can be used once. The browser keeps the token in the URL fragment and sends it to the API in POST bodies, rather than request URLs. Regenerating a pending link replaces its digest and extends expiration by seven days; revoked, accepted, expired, and non-teacher invitations cannot be rotated. The raw regenerated token is returned only in that response, and no invitation email is sent. Pending means an invitation is awaiting activation; Registered means the teacher has accepted and has an active membership at the school. Existing accounts must sign in as the invited email before acceptance. Email delivery and class/subject assignment are not part of this flow.

Attendance, assessment results, and timetable management are available in the school dashboard. Attendance is recorded by class and date for registered students. Assessments require a subject assigned to the class and validate scores against the maximum. Timetable entries require a registered school teacher and reject overlapping times for the same class or teacher. Classes, subjects, sessions, and terms with dependent academic records cannot be deleted.

## Scaling Roadmap
After MVP validation, add:
- Offline mode
- Progress tracking
- Parent portal
- Video lessons
- Advanced analytics
- Mobile native app (React Native/Expo)
- LMS integration