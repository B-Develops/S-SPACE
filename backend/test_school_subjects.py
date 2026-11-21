import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import models
import schemas


class SchoolSubjectManagementTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        main.engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.admin, self.school = self.create_school_admin("admin@example.com", "North School")
        self.school_class = models.Class(school_id=self.school.id, name="Primary 1A")
        self.other_admin, self.other_school = self.create_school_admin(
            "other-admin@example.com", "South School"
        )
        self.other_class = models.Class(school_id=self.other_school.id, name="Other Class")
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

    def test_create_subject_assigns_only_classes_from_school(self):
        created = main.create_school_subject(
            schemas.SchoolSubjectWrite(
                name="  Mathematics  ",
                code=" MATH ",
                class_ids=[self.school_class.id],
            ),
            current_user=self.admin,
            db=self.session,
        )

        self.assertEqual(created["name"], "Mathematics")
        self.assertEqual(created["code"], "MATH")
        self.assertEqual(created["class_ids"], [self.school_class.id])
        self.assertTrue(main._school_setup_tasks(self.school, self.session)["subjects"])

    def test_create_rejects_duplicate_name_and_foreign_or_repeated_class_ids(self):
        main.create_school_subject(
            schemas.SchoolSubjectWrite(name="Mathematics"),
            current_user=self.admin,
            db=self.session,
        )
        with self.assertRaises(main.HTTPException) as duplicate:
            main.create_school_subject(
                schemas.SchoolSubjectWrite(name="Mathematics"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(duplicate.exception.status_code, 409)

        for class_ids in ([self.other_class.id], [self.school_class.id, self.school_class.id]):
            with self.subTest(class_ids=class_ids):
                with self.assertRaises(main.HTTPException) as raised:
                    main.create_school_subject(
                        schemas.SchoolSubjectWrite(
                            name="Science",
                            class_ids=class_ids,
                        ),
                        current_user=self.admin,
                        db=self.session,
                    )
                self.assertEqual(raised.exception.status_code, 400)

    def test_update_replaces_class_assignments_and_clears_blank_code(self):
        subject = models.Subject(
            school_id=self.school.id,
            name="Mathematics",
            code="MATH",
        )
        self.session.add(subject)
        self.session.flush()
        self.session.add(models.ClassSubject(
            class_id=self.school_class.id,
            subject_id=subject.id,
        ))
        second_class = models.Class(school_id=self.school.id, name="Primary 1B")
        self.session.add(second_class)
        self.session.commit()

        updated = main.update_school_subject(
            subject.id,
            schemas.SchoolSubjectWrite(
                name="Mathematics",
                code=" ",
                class_ids=[second_class.id],
            ),
            current_user=self.admin,
            db=self.session,
        )

        self.assertIsNone(updated["code"])
        self.assertEqual(updated["class_ids"], [second_class.id])
        links = self.session.query(models.ClassSubject).filter_by(subject_id=subject.id).all()
        self.assertEqual([link.class_id for link in links], [second_class.id])

    def test_update_rejects_duplicate_subject_and_foreign_subject(self):
        subject = models.Subject(school_id=self.school.id, name="Mathematics")
        self.session.add(subject)
        self.session.add(models.Subject(school_id=self.school.id, name="Science"))
        other_subject = models.Subject(school_id=self.other_school.id, name="Other Subject")
        self.session.add(other_subject)
        self.session.commit()

        with self.assertRaises(main.HTTPException) as duplicate:
            main.update_school_subject(
                subject.id,
                schemas.SchoolSubjectWrite(name="Science"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(duplicate.exception.status_code, 409)

        with self.assertRaises(main.HTTPException) as foreign:
            main.update_school_subject(
                other_subject.id,
                schemas.SchoolSubjectWrite(name="Renamed"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(foreign.exception.status_code, 404)

    def test_delete_removes_class_links_and_recalculates_setup(self):
        subject = models.Subject(school_id=self.school.id, name="Mathematics")
        self.session.add(subject)
        self.session.flush()
        self.session.add(models.ClassSubject(
            class_id=self.school_class.id,
            subject_id=subject.id,
        ))
        self.session.commit()

        result = main.delete_school_subject(
            subject.id,
            current_user=self.admin,
            db=self.session,
        )

        self.assertEqual(result["message"], "Subject deleted")
        self.assertIsNone(self.session.query(models.Subject).filter_by(id=subject.id).first())
        self.assertEqual(self.session.query(models.ClassSubject).filter_by(subject_id=subject.id).count(), 0)
        self.assertFalse(main._school_setup_tasks(self.school, self.session)["subjects"])


if __name__ == "__main__":
    unittest.main()
