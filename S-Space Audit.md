# S-SPACE Audit

**Audit date:** 23 November 2026  
**Scope:** Source-level inventory of the current frontend and FastAPI backend.  
**Runtime status:** Neither app server was listening on the usual local ports during this audit. This is a source audit, not a live browser QA pass. No tests were run. Findings describe the current files, not verified runtime behavior.

## Executive summary

S-SPACE is a multi-role school platform prototype with substantial school operations connected to FastAPI and SQLite. School administrators can manage academic setup, classes, subjects, sessions, attendance, assessment records, timetables, student enrollment, and teacher invitations. Teachers can view assigned classes and publish PDF notes/homework. Students can view class materials and saved grades in standalone student pages.

Several prominent screens are explicitly previews or only partly connected. The in-dashboard student classes/materials/profile views use sample data, while standalone student pages use live APIs. Student onboarding saves only in the browser rather than using the database-backed admissions flow. Feeds are demo content with local interactions; reports show illustrative data. Application document upload records a placeholder rather than persisting an uploaded file. Subscription checkout is a placeholder, and the payment verification endpoint can activate a payment without confirming it with a provider.

The most urgent follow-ups are to secure payment verification, standardize the API URL, implement automatic token refresh, connect the duplicate/demo screens, and replace mocked document upload.

## Status key

- **Connected:** UI calls backend routes and reads/writes database records.
- **Partial:** Some real behavior exists, but an important part is mocked, absent, or inconsistent.
- **Demo:** Preview or browser-local behavior, not a live school feature.
- **Backend only:** API/model exists but a complete user-facing screen was not found.
- **Planned:** UI or project notes call it unfinished.

## Complete page and scene inventory

### Public, authentication, and account setup

| Page | Scenes and purpose | Status |
|---|---|---|
| mobile/index.html | Public welcome page; links to role selection and sign-in. | Presentational entry point. |
| mobile/role-selection.html | Choose school administrator, teacher, or student account path. | Navigation UI; backend enforces access. |
| mobile/signup.html | Create user account and choose role. | Calls registration API. Verification token delivery is development-only; backend prints the token to its console. |
| mobile/login.html | Email/password sign-in; stores returned account/role/tokens and routes to workspace. | API-backed. Bearer tokens are stored in localStorage as well as HTTP-only cookies. |
| mobile/reset-password.html | Reset-password token and new password form. | API-backed, but reset delivery is not real email; token is printed by backend. |
| mobile/register-school.html | School administrator entry page with signup/login links. | Onboarding entry point. |
| mobile/school-wizard.html | Five application steps: school information, location, academic structure, relationship to school, review/submit. Draft autosave. | Application API-backed. Document-upload endpoint is a mock placeholder. |
| mobile/school-wizard-step1.html through step5.html | Compatibility links into the selected step of the main wizard. | Wrappers, not separate implementations. |
| mobile/application-tracking.html | Application status, review messages/timeline, resubmission after requested changes. | Reads application/review APIs. |
| mobile/teacher-invite.html | Preview and accept a school-scoped teacher invitation; supports existing accounts. | API-backed. Admin shares links manually; no invitation email is sent. |

### School administrator workspace — mobile/school-dashboard.html

This is a single-page dashboard. Bottom navigation includes Feed, Overview, and Settings; management scenes are opened from overview/setup.

| Scene | Contents | Status |
|---|---|---|
| Loading, sign-in-required, and error states | Session gate and school record loading/error feedback. | Calls authentication and school APIs. |
| Overview | School identity, onboarding checklist/progress, operational status, refresh action, setup editor. | Connected; readiness derives from saved setup. |
| Setup editor | Profile, sessions, terms, levels, classes, subjects. | Connected to school setup APIs; required levels depend on school type. |
| Feed | Post composer, audience selector, School/Following tabs, samples, replies/load-more controls. | Demo/local state. No feed API or persistent post model was found. Photo/poll affordances are not a complete media/poll feature. |
| Reports | Attendance, enrollment, class and assessment summaries, filters, refresh/export controls. | Partial/demo. UI labels figures illustrative; filters/reporting are not backed by complete report APIs. |
| Settings — profile | School details and location. | Connected. |
| Settings — appearance | Theme preference controls. | Frontend preference only. |
| Settings — account | Signed-in administrator information/actions. | Limited account management. |
| Subscriptions | Basic/Pro cards and details buttons. | Placeholder; UI says pricing/checkout unavailable. Backend routes exist, but no finished checkout UI. |
| Classes | Browse by level, add/edit, inspect roster, delete when not referenced by enrollments. | Connected. Full class detail with timetable and assigned teacher remains unimplemented per project notes. |
| Subjects | Add/edit/delete and assign subjects to classes. | Connected. |
| Academic sessions and terms | Add/edit/delete and select current session/term. | Connected. |
| Attendance | Select class/date, load roster, mark present/absent/late/excused, mark all present, save. | Connected. |
| Results/assessments | Create assessment for a class subject, set maximum, enter/update student scores, delete assessment. | Connected for school administrators; teacher assessment authoring is absent. |
| Timetable | Add/edit/delete weekly class/subject/teacher/day/time entries; reject overlaps. | Connected. |
| Students | Review enrollment applications, approve/reject and assign class; browse/search registered students. | Database-backed school-admin flow. The separate student onboarding page is not connected to this flow. |
| Teachers | Invite teacher, assign role/form class/subjects, list pending/registered teachers, rotate/revoke invitations. | Connected. Link sharing is manual; email delivery is absent. |
| Generic module placeholder | “Coming soon” management module state for sections without implemented controls. | Explicit placeholder. |

### Teacher workspace — mobile/dashboard.html

The page selects teacher or student workspace based on signed-in role.

| Scene | Contents | Status |
|---|---|---|
| Feed | School/community announcement cards. | Hard-coded demo posts; not live feed. |
| Overview | Welcome, class/resource summary and getting-started guidance. | Mixed; assignment/account data partly live, overview cards mostly informational. |
| My classes | Assigned class and subject cards. | Connected to teacher class/assignment API. |
| Class detail | Class materials, subject selector, upload form for PDF note/homework, title/content/due date. | Connected. Backend validates teacher school membership and class/subject assignment, validates PDF type/size/signature, stores PDF on local disk, and saves metadata/storage key to SQLite by default. Student download checks approved enrollment, active school membership and class-subject link. |
| Resources | Class materials/timetable guidance. | Informational placeholder; no teacher resource library or timetable view. |
| Account | Teacher role, form class, subjects, profile. | Assignment details loaded from API. |
| Tests/assignments | Teacher-created tests, student submissions, marking/feedback. | Not implemented as teacher workflow. Admin assessment entry exists separately; teacher homework currently publishes a PDF material, with no submission/grading cycle. |

### Student standalone pages

Standalone student pages use mobile/student-dashboard.js, generated bottom navigation, and live API requests for classes, materials/downloads, and grades.

| Page | Contents | Status |
|---|---|---|
| mobile/student-overview.html | Greeting, enrollment/application card, overview cards. | Greeting uses account data. Enrollment reads browser-local demo data; school preview cards remain fixed/sample. |
| mobile/student-feed.html | School feed preview. | Demo; live school posts are explicitly not connected. |
| mobile/student-classes.html | Approved classes and linked subjects; opens a subject page. | Connected to student classes API. |
| mobile/student-class.html | Subject detail, notes, homework, due dates, PDF download. | Connected to materials and protected-download APIs. |
| mobile/student-grades.html | Average, assessment/subject counts, grades table. | Connected to saved grade API. |
| mobile/student-profile.html | Account name/email and school/class/term details. | Name/email account-driven; school/class/term are hard-coded preview values. |
| mobile/student-onboarding.html | Search sample schools, choose one, enter details, review and confirm application/reference. | Browser-local demo only; does not call backend admissions routes. |

### Student scenes embedded in mobile/dashboard.html

The same dashboard contains student Feed, Overview, Classes, Subject, Grades and Profile scenes. Its class/subject materials and profile content are marked sample/demo and are not wired to the live class/material APIs. The standalone student pages are the connected version. Users therefore encounter two different student experiences.

## Feature ledger

### Implemented and substantially connected

- Multi-role registration/login and school-scoped memberships.
- Password hashing, access/refresh JWTs, logout, password reset endpoints.
- School application draft/update/submit and reviewer actions.
- School administrator dashboard and school-scoped profile/setup.
- School-type-aware education levels, sessions/terms, classes, subjects and class-subject links.
- Admin student application review, approval/rejection, class assignment and student lists.
- School-scoped teacher invitations and assignments to form class/subjects; invitation tokens are one-time, expiring digests.
- Attendance by class/date, with present/absent/late/excused states.
- Admin assessment creation and score entry with maximum-score validation.
- Weekly timetable create/edit/delete and class/teacher overlap validation.
- Teacher class/subject list and teacher PDF note/homework publishing.
- Student class/subject listing, material display/download, and grade display.
- Notification list/read endpoints.
- Plan/subscription/payment models and backend endpoints (integration incomplete).
- Backend test files exist for sessions, classes, academic features, subjects, setup, student enrollment and teacher invitations.

### Partial, demo-only, or not built

- **API URL mismatch:** README documents port 8000; most frontend pages hard-code 8001, while application-tracking uses 8000. Some pages use localhost and others 127.0.0.1. Following the README may cause failed fetches or different pages connecting to different backends.
- **Token renewal:** Access tokens expire after one hour. A refresh endpoint and refresh cookie exist, but page request helpers do not refresh/retry after 401. This explains “Invalid token” in Classes after expiry.
- **Duplicate student experiences:** dashboard.html student panels are preview content; separate student pages call the live APIs. Pick one canonical flow or clearly label previews.
- **Student self-enrollment:** current onboarding uses three hard-coded schools and browser localStorage; connect it to the backend application and school approval flow.
- **Feed:** posts, follows/audience filtering, replies, photos, polls and pagination are demo/local. No persistent feed API/model found.
- **Reports/export:** visible figures/filters are illustrative/incomplete; connect to saved records and produce exports based on selected filters.
- **Application documents:** applications document endpoint creates a fixed placeholder record (doc.pdf and /uploads/doc.pdf), not a validated or stored upload.
- **Teacher tests/homework:** add teacher test authoring, student access/submissions, marking/feedback and homework lifecycle if intended. Current homework is a PDF material post.
- **Admin class detail:** roster management exists; detailed timetable/teacher view is listed as follow-up and not implemented.
- **Teacher timetable/resources:** informational copy only; no teacher-facing timetable/resource library.
- **Student profile/overview:** school/class/term and application state are still sample/local data.
- **Email:** verification/reset tokens are printed to console. Teacher invitation link is returned for manual sharing.
- **Payments:** checkout UI is a placeholder. Critical: /payments/verify/{reference} marks payment success without contacting a payment provider, and webhook handling does not verify provider signatures. Do not rely on or enable real payments in this state.
- **Platform administrator UI:** /admin/* APIs support stats and application review, but no platform-admin frontend page was found.
- **Legacy docs/seed:** README still describes lesson/assignment/leaderboard endpoints and legacy credentials that do not appear in current route inventory. Its run instructions use port 8000, unlike most page API URLs.
- **SQLite path:** SQLite URL is relative to current working directory. Both root school_app.db and backend/school_app.db exist; launching from different directories can open different datasets. PostgreSQL is not required for current local setup.
- **Deployment:** localhost API URLs, localhost-only CORS, and secure=False auth cookies are development-only settings.

## Backend route coverage by domain

- **Authentication:** register, email verification, login, refresh, logout, forgot/reset password, current user.
- **School application/review:** draft create/read/update, mock document record, submit, applicant review history, admin list/detail/review.
- **School setup:** checklist, profile, generic setup, level classification, class CRUD, subject CRUD, sessions/terms CRUD.
- **Students:** classes/subjects/materials/grades, pending/registered lists, application submit/approve/reject, import, protected material download.
- **Staff/teachers:** invite/list/assignment, invitation preview/accept/rotate/revoke, teacher assignment/class/material APIs.
- **School operations:** attendance, assessments/results, timetable.
- **Admin services:** notifications, plans, subscriptions, payment init/verify/webhook, platform admin stats/application review.
- **Not present in current route inventory:** live feed/posts, student assignment submissions/teacher marking, teacher-created tests, full report/export APIs, payment provider verification, platform-admin frontend.

## Security, reliability, and UX notes

1. **Payment verification is the highest-risk finding.** Current verify and webhook paths can mark payments/subscriptions successful without provider-confirmed payment; webhook signature verification was not found.
2. backend/auth.py contains a development fallback JWT secret. Configure a strong stable SECRET_KEY outside local development; changing it invalidates active tokens.
3. One-hour access tokens are a reasonable security boundary, but the frontend should refresh silently with the refresh cookie instead of exposing “Invalid token” and requiring sign-in.
4. Login returns bearer tokens to JavaScript and pages store them in localStorage in addition to HTTP-only cookies. Prefer one intentional session strategy and avoid exposing/persisting refresh tokens in JavaScript storage.
5. Class PDFs use local filesystem storage. This is suitable for current local SQLite development, but deployment needs persistent storage/backup and coordinated file cleanup on material deletion.
6. Runtime layout, keyboard navigation, browser console, navigation behavior and backend responses were not inspected live because services were not listening.

## Recommended work order

### P0 — before real money or external users

- Verify payments server-side with the provider; validate webhook signatures/idempotency; restrict subscription/payment operations to the correct school administrator and school.
- Replace development secrets and local-only CORS, cookie and API URL settings for a deployed environment.

### P1 — core flow reliability

- Standardize API base URL/port across all pages and update README run instructions.
- Automatically refresh access tokens and retry a failed request once; clear session only if refresh fails.
- Connect student onboarding to backend admissions; remove or label duplicate demo student panels.
- Persist feed posts/audience behavior or remove nonfunctional feed controls.
- Replace mock application document handling with validated storage and metadata.
- Make reports use stored records and implement real filtered CSV export.
- Add platform-admin UI for existing review APIs.
- Add the teacher test and student submission/marking flow if this remains a product requirement.

### P2 — completeness and maintenance

- Add admin class detail with timetable/assigned teacher.
- Add teacher timetable/resources view.
- Replace hard-coded student profile and overview data with API results.
- Add email and teacher invitation delivery.
- Configure a canonical SQLite path for local runs and document which seed file/account is current.
- Once servers are available, run backend tests and role-by-role browser QA; add coverage for refresh, upload/download eligibility, reports, and payment authorization.

## Files reviewed

- Frontend page inventory under mobile/: landing, role selection, login/signup/reset, school registration/wizard/tracking, teacher invite, combined dashboard, school dashboard/materials, and student overview/feed/classes/class detail/grades/profile/onboarding.
- Backend implementation/configuration: backend/main.py, models.py, schemas.py, auth.py, database.py, seed.py, seed_accepted_school.py.
- Documentation: README.md, docs/PROGRESS.md, docs/STUDENT_DASHBOARD_FOLLOW_UP.md.
- Existing test files inventoried but not run.
