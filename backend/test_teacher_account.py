import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import auth
import main
import models
import schemas


class TeacherAccountTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        main.engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.school = models.School(
            name="Account Test School",
            school_type="secondary",
            ownership_type="private",
            status="approved",
        )
        self.teacher = models.User(
            email="teacher-account@example.com",
            password_hash=auth.hash_password("Current-password-123"),
            first_name="Taylor",
            last_name="Teacher",
            role="teacher",
        )
        self.session.add_all([self.school, self.teacher])
        self.session.flush()
        self.teacher_role = models.Role(name="teacher", school_id=self.school.id)
        self.session.add(self.teacher_role)
        self.session.flush()
        self.membership = models.SchoolMembership(
            user_id=self.teacher.id,
            school_id=self.school.id,
            role_id=self.teacher_role.id,
            is_active=True,
            teacher_role="subject_teacher",
        )
        self.session.add(self.membership)
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_profile_updates_only_permitted_personal_fields(self):
        payload = schemas.TeacherProfileUpdate.model_validate({
            "first_name": "Taylor Jane",
            "last_name": "Teacher",
            "phone": "08012345678",
            "email": "changed@example.com",
            "role": "school",
            "school_id": "another-school",
            "teacher_role": "form_teacher",
        })

        result = main.update_my_teacher_account(payload, self.teacher, self.session)

        self.assertEqual(result["full_name"], "Taylor Jane Teacher")
        self.assertEqual(result["phone"], "08012345678")
        self.assertEqual(result["school"]["id"], self.school.id)
        self.assertEqual(result["designation"], "Subject teacher")
        self.assertEqual(self.teacher.email, "teacher-account@example.com")
        self.assertEqual(self.teacher.role, "teacher")
        self.assertEqual(self.membership.teacher_role, "subject_teacher")

    def test_password_change_requires_current_password_and_persists_new_hash(self):
        with self.assertRaises(HTTPException) as invalid_password:
            main.change_my_teacher_password(
                schemas.TeacherPasswordChange(
                    current_password="wrong-password",
                    new_password="New-password-456",
                    confirm_password="New-password-456",
                ),
                self.teacher,
                self.session,
            )
        self.assertEqual(invalid_password.exception.status_code, 400)

        main.change_my_teacher_password(
            schemas.TeacherPasswordChange(
                current_password="Current-password-123",
                new_password="New-password-456",
                confirm_password="New-password-456",
            ),
            self.teacher,
            self.session,
        )

        self.assertTrue(auth.verify_password("New-password-456", self.teacher.password_hash))

    def test_notification_preferences_are_saved_per_teacher(self):
        payload = schemas.TeacherNotificationPreferencesUpdate(
            in_app_notifications=True,
            assignment_notifications=False,
            announcement_notifications=True,
            timetable_change_notifications=False,
            school_update_notifications=True,
        )

        saved = main.update_my_teacher_preferences(payload, self.teacher, self.session)
        loaded = main.get_my_teacher_preferences(self.teacher, self.session)

        self.assertEqual(saved, loaded)
        self.assertFalse(loaded["assignment_notifications"])
        self.assertFalse(loaded["timetable_change_notifications"])

    def test_account_endpoints_reject_non_teacher_accounts(self):
        student = models.User(
            email="student-account@example.com",
            password_hash="unused",
            first_name="Sam",
            last_name="Student",
            role="student",
        )
        self.session.add(student)
        self.session.commit()

        with self.assertRaises(HTTPException) as rejected:
            main.get_my_teacher_account(student, self.session)

        self.assertEqual(rejected.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
