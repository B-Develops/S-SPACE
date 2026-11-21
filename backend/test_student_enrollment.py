import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import models
import schemas


class StudentEnrollmentTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        main.engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.admin, self.school = self.create_school_admin("admin@example.com", "North School")
        self.class_a = models.Class(school_id=self.school.id, name="Primary 1")
        self.class_b = models.Class(school_id=self.school.id, name="Primary 2")
        self.other_admin, self.other_school = self.create_school_admin(
            "other-admin@example.com", "South School"
        )
        self.other_class = models.Class(school_id=self.other_school.id, name="Other School Class")
        self.session.add_all([self.class_a, self.class_b, self.other_class])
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

    def application(self, email="sam.student@example.com", requested_class_id=None):
        return schemas.StudentApplicationCreate(
            first_name="Sam",
            last_name="Student",
            email=email,
            phone="+2348000000000",
            requested_class_id=requested_class_id,
        )

    def test_application_is_pending_and_scoped_to_admin_school(self):
        created = main.create_student_application(
            self.application(requested_class_id=self.class_a.id),
            current_user=self.admin,
            db=self.session,
        )
        self.assertEqual(created["status"], "pending")
        self.assertEqual(created["requested_class"]["name"], "Primary 1")
        self.assertEqual(len(main.list_pending_students(self.admin, self.session)), 1)
        self.assertEqual(main.list_pending_students(self.other_admin, self.session), [])

    def test_application_rejects_class_from_another_school(self):
        with self.assertRaises(main.HTTPException) as raised:
            main.create_student_application(
                self.application(requested_class_id=self.other_class.id),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(self.session.query(models.StudentEnrollment).count(), 0)

    def test_duplicate_user_or_application_email_is_rejected(self):
        self.session.add(models.User(
            email="sam.student@example.com",
            password_hash="unused",
            first_name="Existing",
            last_name="Account",
        ))
        self.session.commit()
        with self.assertRaises(main.HTTPException) as raised:
            main.create_student_application(
                self.application(),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 409)

        self.session.query(models.User).filter_by(email="sam.student@example.com").delete()
        self.session.commit()
        main.create_student_application(self.application(), self.admin, self.session)
        with self.assertRaises(main.HTTPException) as raised:
            main.create_student_application(
                self.application(email="SAM.STUDENT@EXAMPLE.COM"),
                self.admin,
                self.session,
            )
        self.assertEqual(raised.exception.status_code, 409)
        with self.assertRaises(main.HTTPException) as raised:
            main.create_student_application(self.application(), self.other_admin, self.session)
        self.assertEqual(raised.exception.status_code, 409)

    def test_approval_creates_active_student_membership_and_class_roster(self):
        created = main.create_student_application(self.application(), self.admin, self.session)
        approved = main.approve_student_application(
            created["id"],
            schemas.StudentEnrollmentApproval(class_id=self.class_b.id),
            current_user=self.admin,
            db=self.session,
        )
        self.assertEqual(approved["status"], "approved")
        self.assertTrue(approved["activation_token"])
        student_user = self.session.query(models.User).filter_by(email="sam.student@example.com").one()
        self.assertFalse(main.auth.verify_password("student123", student_user.password_hash))
        main.reset_password(
            schemas.ResetPassword(
                token=approved["activation_token"],
                new_password="A-safe-new-password-123",
                confirm_password="A-safe-new-password-123",
            ),
            self.session,
        )
        self.session.refresh(student_user)
        self.assertTrue(main.auth.verify_password("A-safe-new-password-123", student_user.password_hash))
        self.assertIsNone(student_user.password_reset_token)
        membership = self.session.query(models.SchoolMembership).join(
            models.User, models.User.id == models.SchoolMembership.user_id
        ).filter(models.User.email == "sam.student@example.com").one()
        self.assertTrue(membership.is_active)
        self.assertEqual(membership.role.name, "student")
        roster = main.list_registered_students(self.admin, self.session)
        self.assertEqual(len(roster), 1)
        self.assertEqual(roster[0]["class_name"], "Primary 2")
        self.assertEqual(roster[0]["email"], "sam.student@example.com")
        self.assertEqual(main.list_pending_students(self.admin, self.session), [])

    def test_approval_requires_valid_school_class_and_pending_state(self):
        created = main.create_student_application(self.application(), self.admin, self.session)
        with self.assertRaises(main.HTTPException) as raised:
            main.approve_student_application(
                created["id"],
                schemas.StudentEnrollmentApproval(class_id=self.other_class.id),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 400)
        main.approve_student_application(
            created["id"],
            schemas.StudentEnrollmentApproval(class_id=self.class_a.id),
            current_user=self.admin,
            db=self.session,
        )
        with self.assertRaises(main.HTTPException) as raised:
            main.approve_student_application(
                created["id"],
                schemas.StudentEnrollmentApproval(class_id=self.class_a.id),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_rejection_removes_application_from_active_lists_and_cannot_transition_again(self):
        created = main.create_student_application(self.application(), self.admin, self.session)
        rejected = main.reject_student_application(created["id"], self.admin, self.session)
        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(main.list_pending_students(self.admin, self.session), [])
        self.assertEqual(main.list_registered_students(self.admin, self.session), [])
        with self.assertRaises(main.HTTPException) as raised:
            main.reject_student_application(created["id"], self.admin, self.session)
        self.assertEqual(raised.exception.status_code, 409)

    def test_foreign_school_admin_cannot_read_or_change_application(self):
        created = main.create_student_application(self.application(), self.admin, self.session)
        self.assertEqual(main.list_pending_students(self.other_admin, self.session), [])
        with self.assertRaises(main.HTTPException) as raised:
            main.approve_student_application(
                created["id"],
                schemas.StudentEnrollmentApproval(class_id=self.other_class.id),
                current_user=self.other_admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 404)

    def test_non_admin_membership_is_denied(self):
        teacher = models.User(
            email="teacher@example.com",
            password_hash="unused",
            first_name="Taylor",
            last_name="Teacher",
            role="teacher",
        )
        role = models.Role(name="teacher", school_id=self.school.id)
        self.session.add_all([teacher, role])
        self.session.flush()
        self.session.add(models.SchoolMembership(
            user_id=teacher.id,
            school_id=self.school.id,
            role_id=role.id,
            is_active=True,
        ))
        self.session.commit()
        with self.assertRaises(main.HTTPException) as raised:
            main.list_pending_students(teacher, self.session)
        self.assertEqual(raised.exception.status_code, 403)

    def test_legacy_import_records_pending_applications_without_accounts(self):
        result = main.import_students(
            self.school.id,
            [self.application()],
            current_user=self.admin,
            db=self.session,
        )
        self.assertEqual(result, {"created": 1, "status": "pending"})
        self.assertEqual(main.list_pending_students(self.admin, self.session)[0]["email"], "sam.student@example.com")
        self.assertIsNone(self.session.query(models.User).filter_by(email="sam.student@example.com").first())
        with self.assertRaises(main.HTTPException) as raised:
            main.import_students(
                self.other_school.id,
                [self.application(email="other@example.com")],
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
