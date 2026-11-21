import unittest
from datetime import date, time

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import models
import schemas


class SchoolAcademicFeatureTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        main.engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.admin, self.school = self.create_school_admin("admin@example.com", "North School")
        self.other_admin, self.other_school = self.create_school_admin(
            "other-admin@example.com", "South School"
        )
        self.school_class = models.Class(school_id=self.school.id, name="Primary 1A")
        self.other_class = models.Class(school_id=self.other_school.id, name="Other Class")
        self.subject = models.Subject(school_id=self.school.id, name="Mathematics")
        self.other_subject = models.Subject(school_id=self.other_school.id, name="Science")
        self.session.add_all([
            self.school_class, self.other_class, self.subject, self.other_subject,
        ])
        self.session.flush()
        self.session.add(models.ClassSubject(
            class_id=self.school_class.id,
            subject_id=self.subject.id,
        ))
        self.student = self.create_member("student@example.com", self.school, "student")
        self.other_student = self.create_member("other-student@example.com", self.other_school, "student")
        self.teacher = self.create_member("teacher@example.com", self.school, "teacher")
        self.enroll(self.student, self.school, self.school_class)
        self.enroll(self.other_student, self.other_school, self.other_class)
        self.academic_session = models.AcademicSession(school_id=self.school.id, name="2026/2027")
        self.session.add(self.academic_session)
        self.session.flush()
        self.term = models.AcademicTerm(
            school_id=self.school.id,
            session_id=self.academic_session.id,
            name="First Term",
        )
        self.session.add(self.term)
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def create_school_admin(self, email, name):
        school = models.School(
            name=name,
            school_type="primary",
            ownership_type="private",
            status="approved",
        )
        user = models.User(
            email=email,
            password_hash="unused",
            first_name="School",
            last_name="Admin",
            role="school",
        )
        self.session.add_all([school, user])
        self.session.flush()
        role = models.Role(name="school_admin", school_id=school.id)
        self.session.add(role)
        self.session.flush()
        self.session.add(models.SchoolMembership(
            user_id=user.id,
            school_id=school.id,
            role_id=role.id,
            is_active=True,
        ))
        self.session.flush()
        return user, school

    def create_member(self, email, school, role_name):
        user = models.User(
            email=email,
            password_hash="unused",
            first_name=role_name.title(),
            last_name="User",
            role=role_name,
        )
        self.session.add(user)
        self.session.flush()
        role = self.session.query(models.Role).filter_by(
            school_id=school.id,
            name=role_name,
        ).first()
        if not role:
            role = models.Role(name=role_name, school_id=school.id)
            self.session.add(role)
            self.session.flush()
        self.session.add(models.SchoolMembership(
            user_id=user.id,
            school_id=school.id,
            role_id=role.id,
            is_active=True,
        ))
        self.session.flush()
        return user

    def enroll(self, user, school, school_class):
        self.session.add(models.StudentEnrollment(
            school_id=school.id,
            first_name=user.first_name,
            last_name=user.last_name,
            email=user.email,
            assigned_class_id=school_class.id,
            user_id=user.id,
            status="approved",
        ))
        self.session.flush()

    def test_attendance_batch_upserts_registered_students_and_rejects_foreign_roster(self):
        payload = schemas.AttendanceBatchWrite(
            class_id=self.school_class.id,
            attendance_date=date(2026, 9, 1),
            records=[schemas.AttendanceMark(
                student_id=self.student.id,
                status="present",
                note="On time",
            )],
        )
        saved = main.save_school_attendance(payload, self.admin, self.session)
        self.assertEqual(saved["count"], 1)

        updated_payload = schemas.AttendanceBatchWrite(
            class_id=self.school_class.id,
            attendance_date=date(2026, 9, 1),
            records=[schemas.AttendanceMark(
                student_id=self.student.id,
                status="late",
            )],
        )
        main.save_school_attendance(updated_payload, self.admin, self.session)
        attendance = main.get_school_attendance(
            self.school_class.id,
            date(2026, 9, 1),
            self.admin,
            self.session,
        )
        self.assertEqual(len(attendance["students"]), 1)
        self.assertEqual(attendance["students"][0]["status"], "late")

        foreign_payload = schemas.AttendanceBatchWrite(
            class_id=self.school_class.id,
            attendance_date=date(2026, 9, 1),
            records=[schemas.AttendanceMark(
                student_id=self.other_student.id,
                status="absent",
            )],
        )
        with self.assertRaises(main.HTTPException) as raised:
            main.save_school_attendance(foreign_payload, self.admin, self.session)
        self.assertEqual(raised.exception.status_code, 400)

        duplicate_payload = schemas.AttendanceBatchWrite(
            class_id=self.school_class.id,
            attendance_date=date(2026, 9, 1),
            records=[
                schemas.AttendanceMark(student_id=self.student.id, status="present"),
                schemas.AttendanceMark(student_id=self.student.id, status="late"),
            ],
        )
        with self.assertRaises(main.HTTPException) as duplicate:
            main.save_school_attendance(duplicate_payload, self.admin, self.session)
        self.assertEqual(duplicate.exception.status_code, 400)

    def test_assessment_creation_and_scores_validate_scope_and_maximum(self):
        created = main.create_school_assessment(
            schemas.AssessmentCreate(
                title="Mid-term test",
                class_id=self.school_class.id,
                subject_id=self.subject.id,
                session_id=self.academic_session.id,
                term_id=self.term.id,
                max_score=50,
            ),
            self.admin,
            self.session,
        )
        saved = main.save_school_assessment_scores(
            created["id"],
            schemas.AssessmentScoresWrite(records=[
                schemas.AssessmentScore(student_id=self.student.id, score=42.5),
            ]),
            self.admin,
            self.session,
        )
        self.assertEqual(saved["count"], 1)
        listed = main.list_school_assessments(self.admin, self.session)
        self.assertEqual(listed[0]["results"][0]["score"], 42.5)
        self.assertEqual(listed[0]["term_name"], "First Term")

        with self.assertRaises(main.HTTPException) as too_high:
            main.save_school_assessment_scores(
                created["id"],
                schemas.AssessmentScoresWrite(records=[
                    schemas.AssessmentScore(student_id=self.student.id, score=51),
                ]),
                self.admin,
                self.session,
            )
        self.assertEqual(too_high.exception.status_code, 400)

        with self.assertRaises(main.HTTPException) as foreign_subject:
            main.create_school_assessment(
                schemas.AssessmentCreate(
                    title="Other subject",
                    class_id=self.school_class.id,
                    subject_id=self.other_subject.id,
                    max_score=100,
                ),
                self.admin,
                self.session,
            )
        self.assertEqual(foreign_subject.exception.status_code, 400)

        with self.assertRaises(main.HTTPException) as delete_session:
            main.delete_school_academic_session(
                self.academic_session.id,
                self.admin,
                self.session,
            )
        self.assertEqual(delete_session.exception.status_code, 409)

        with self.assertRaises(main.HTTPException) as remove_assignment:
            main.update_school_subject(
                self.subject.id,
                schemas.SchoolSubjectWrite(name="Mathematics", class_ids=[]),
                self.admin,
                self.session,
            )
        self.assertEqual(remove_assignment.exception.status_code, 409)

    def test_timetable_blocks_overlapping_class_and_teacher_entries(self):
        payload = schemas.TimetableEntryWrite(
            class_id=self.school_class.id,
            subject_id=self.subject.id,
            teacher_id=self.teacher.id,
            weekday=0,
            start_time=time(9, 0),
            end_time=time(10, 0),
            room="Room 4",
        )
        created = main.create_school_timetable_entry(payload, self.admin, self.session)
        self.assertEqual(created["class_name"], "Primary 1A")
        self.assertEqual(created["teacher_name"], "Teacher User")

        conflict = schemas.TimetableEntryWrite(
            class_id=self.school_class.id,
            subject_id=self.subject.id,
            teacher_id=self.teacher.id,
            weekday=0,
            start_time=time(9, 30),
            end_time=time(10, 30),
        )
        with self.assertRaises(main.HTTPException) as raised:
            main.create_school_timetable_entry(conflict, self.admin, self.session)
        self.assertEqual(raised.exception.status_code, 409)

        adjacent = schemas.TimetableEntryWrite(
            class_id=self.school_class.id,
            subject_id=self.subject.id,
            teacher_id=self.teacher.id,
            weekday=0,
            start_time=time(10, 0),
            end_time=time(11, 0),
        )
        main.create_school_timetable_entry(adjacent, self.admin, self.session)
        other_class = models.Class(school_id=self.school.id, name="Primary 1B")
        self.session.add(other_class)
        self.session.flush()
        self.session.add(models.ClassSubject(class_id=other_class.id, subject_id=self.subject.id))
        self.session.commit()
        teacher_conflict = schemas.TimetableEntryWrite(
            class_id=other_class.id,
            subject_id=self.subject.id,
            teacher_id=self.teacher.id,
            weekday=0,
            start_time=time(9, 15),
            end_time=time(9, 45),
        )
        with self.assertRaises(main.HTTPException) as teacher_overlap:
            main.create_school_timetable_entry(teacher_conflict, self.admin, self.session)
        self.assertEqual(teacher_overlap.exception.status_code, 409)

        invalid_time = schemas.TimetableEntryWrite(
            class_id=other_class.id,
            subject_id=self.subject.id,
            teacher_id=self.teacher.id,
            weekday=1,
            start_time=time(11, 0),
            end_time=time(10, 0),
        )
        with self.assertRaises(main.HTTPException) as time_error:
            main.create_school_timetable_entry(invalid_time, self.admin, self.session)
        self.assertEqual(time_error.exception.status_code, 400)
        self.assertEqual(len(main.list_school_timetable(self.admin, self.session)), 2)


if __name__ == "__main__":
    unittest.main()
