import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import models
import schemas


class SchoolClassManagementTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        main.engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.admin, self.school = self.create_school_admin("admin@example.com", "North School")
        self.level = models.EducationalLevel(
            school_id=self.school.id,
            name="Primary 1",
            level_type="primary",
        )
        self.school_class = models.Class(
            school_id=self.school.id,
            name="Primary 1A",
            level=self.level,
        )
        self.other_admin, self.other_school = self.create_school_admin(
            "other-admin@example.com", "South School"
        )
        self.other_level = models.EducationalLevel(
            school_id=self.other_school.id,
            name="Other Primary",
            level_type="primary",
        )
        self.other_class = models.Class(
            school_id=self.other_school.id,
            name="Other Class",
            level=self.other_level,
        )
        self.session.add_all([self.school_class, self.other_class])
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

    def test_update_changes_name_and_level_within_admin_school(self):
        next_level = models.EducationalLevel(
            school_id=self.school.id,
            name="Primary 2",
            level_type="primary",
        )
        self.session.add(next_level)
        self.session.flush()

        updated = main.update_school_class(
            self.school_class.id,
            schemas.SchoolClassUpdate(name="  Primary 2A  ", level_id=next_level.id),
            current_user=self.admin,
            db=self.session,
        )

        self.assertEqual(updated["name"], "Primary 2A")
        self.assertEqual(self.school_class.level_id, next_level.id)

    def test_create_trims_name_and_rejects_duplicate(self):
        created = main.create_school_setup_item(
            "class",
            schemas.SchoolSetupItemCreate(name="  Primary 1B  ", level_id=self.level.id),
            current_user=self.admin,
            db=self.session,
        )
        self.assertEqual(created["name"], "Primary 1B")

        with self.assertRaises(main.HTTPException) as raised:
            main.create_school_setup_item(
                "class",
                schemas.SchoolSetupItemCreate(name="Primary 1B"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_update_rejects_duplicate_name_and_foreign_level(self):
        duplicate_class = models.Class(
            school_id=self.school.id,
            name="Primary 1B",
            level_id=self.level.id,
        )
        self.session.add(duplicate_class)
        self.session.flush()
        with self.assertRaises(main.HTTPException) as duplicate:
            main.update_school_class(
                self.school_class.id,
                schemas.SchoolClassUpdate(name="Primary 1B"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(duplicate.exception.status_code, 409)

        with self.assertRaises(main.HTTPException) as foreign_level:
            main.update_school_class(
                self.school_class.id,
                schemas.SchoolClassUpdate(name="Renamed", level_id=self.other_level.id),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(foreign_level.exception.status_code, 400)
        self.assertEqual(self.school_class.name, "Primary 1A")

    def test_update_rejects_class_from_another_school(self):
        with self.assertRaises(main.HTTPException) as raised:
            main.update_school_class(
                self.other_class.id,
                schemas.SchoolClassUpdate(name="Renamed"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 404)

    def test_delete_removes_unreferenced_class_and_updates_setup(self):
        result = main.delete_school_class(
            self.school_class.id,
            current_user=self.admin,
            db=self.session,
        )

        self.assertEqual(result["message"], "Class deleted")
        self.assertIsNone(self.session.query(models.Class).filter_by(id=self.school_class.id).first())
        self.assertFalse(main._school_setup_tasks(self.school, self.session)["classes"])

    def test_delete_rejects_classes_referenced_by_student_enrollments(self):
        assigned_class = models.Class(school_id=self.school.id, name="Primary 1B")
        self.session.add(assigned_class)
        self.session.flush()
        self.session.add_all([
            models.StudentEnrollment(
                school_id=self.school.id,
                first_name="Pending",
                last_name="Student",
                email="pending@example.com",
                requested_class_id=self.school_class.id,
                status="pending",
            ),
            models.StudentEnrollment(
                school_id=self.school.id,
                first_name="Registered",
                last_name="Student",
                email="registered@example.com",
                assigned_class_id=assigned_class.id,
                status="approved",
            ),
        ])
        self.session.commit()

        for school_class in (self.school_class, assigned_class):
            with self.subTest(class_name=school_class.name):
                with self.assertRaises(main.HTTPException) as raised:
                    main.delete_school_class(
                        school_class.id,
                        current_user=self.admin,
                        db=self.session,
                    )
                self.assertEqual(raised.exception.status_code, 409)

    def test_delete_cannot_access_another_school_class(self):
        with self.assertRaises(main.HTTPException) as raised:
            main.delete_school_class(
                self.other_class.id,
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
