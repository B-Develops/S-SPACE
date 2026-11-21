import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import models
import schemas


class SchoolAcademicSessionManagementTests(unittest.TestCase):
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

    def add_session(self, name):
        item = models.AcademicSession(school_id=self.school.id, name=name)
        self.session.add(item)
        self.session.flush()
        return item

    def test_create_trims_name_defaults_first_session_current_and_rejects_duplicate(self):
        first = main.create_school_academic_session(
            schemas.SchoolAcademicSessionWrite(name="  2026/2027  "),
            current_user=self.admin,
            db=self.session,
        )
        self.assertEqual(first["name"], "2026/2027")
        self.assertTrue(first["is_current"])

        with self.assertRaises(main.HTTPException) as duplicate:
            main.create_school_academic_session(
                schemas.SchoolAcademicSessionWrite(name="2026/2027"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(duplicate.exception.status_code, 409)

    def test_switching_current_session_leaves_only_one_current(self):
        first = self.add_session("2025/2026")
        first.is_current = True
        second = self.add_session("2026/2027")
        self.session.commit()

        main.update_school_academic_session(
            second.id,
            schemas.SchoolAcademicSessionWrite(name=second.name, is_current=True),
            current_user=self.admin,
            db=self.session,
        )

        self.session.refresh(first)
        self.session.refresh(second)
        self.assertFalse(first.is_current)
        self.assertTrue(second.is_current)

    def test_create_and_switch_current_terms_are_scoped_to_session(self):
        first_session = self.add_session("2025/2026")
        second_session = self.add_session("2026/2027")
        first_term = main.create_school_academic_term(
            first_session.id,
            schemas.SchoolAcademicTermWrite(name="First Term"),
            current_user=self.admin,
            db=self.session,
        )
        second_term = main.create_school_academic_term(
            first_session.id,
            schemas.SchoolAcademicTermWrite(name="Second Term"),
            current_user=self.admin,
            db=self.session,
        )
        other_session_term = main.create_school_academic_term(
            second_session.id,
            schemas.SchoolAcademicTermWrite(name="First Term"),
            current_user=self.admin,
            db=self.session,
        )
        self.assertTrue(first_term["is_current"])
        self.assertFalse(second_term["is_current"])
        self.assertTrue(other_session_term["is_current"])

        main.update_school_academic_term(
            second_term["id"],
            schemas.SchoolAcademicTermWrite(name="Second Term", is_current=True),
            current_user=self.admin,
            db=self.session,
        )
        terms = self.session.query(models.AcademicTerm).filter(
            models.AcademicTerm.session_id == first_session.id,
        ).all()
        self.assertEqual(sum(term.is_current for term in terms), 1)
        self.assertTrue(next(term for term in terms if term.id == second_term["id"]).is_current)

        with self.assertRaises(main.HTTPException) as duplicate:
            main.create_school_academic_term(
                first_session.id,
                schemas.SchoolAcademicTermWrite(name="Second Term"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(duplicate.exception.status_code, 409)

    def test_deleting_current_term_selects_another_term_in_same_session(self):
        session = self.add_session("2026/2027")
        current = models.AcademicTerm(
            school_id=self.school.id,
            session_id=session.id,
            name="First Term",
            is_current=True,
        )
        replacement = models.AcademicTerm(
            school_id=self.school.id,
            session_id=session.id,
            name="Second Term",
        )
        other_session = self.add_session("2025/2026")
        other_term = models.AcademicTerm(
            school_id=self.school.id,
            session_id=other_session.id,
            name="First Term",
            is_current=True,
        )
        self.session.add_all([current, replacement, other_term])
        self.session.commit()

        main.delete_school_academic_term(current.id, self.admin, self.session)

        self.session.refresh(replacement)
        self.session.refresh(other_term)
        self.assertTrue(replacement.is_current)
        self.assertTrue(other_term.is_current)

    def test_delete_session_cascades_terms_and_selects_replacement_session(self):
        current = self.add_session("2025/2026")
        current.is_current = True
        replacement = self.add_session("2026/2027")
        term = models.AcademicTerm(
            school_id=self.school.id,
            session_id=current.id,
            name="First Term",
            is_current=True,
        )
        self.session.add(term)
        self.session.commit()

        main.delete_school_academic_session(current.id, self.admin, self.session)

        self.assertIsNone(self.session.query(models.AcademicSession).filter_by(id=current.id).first())
        self.assertIsNone(self.session.query(models.AcademicTerm).filter_by(id=term.id).first())
        self.session.refresh(replacement)
        self.assertTrue(replacement.is_current)
        self.assertTrue(main._school_setup_tasks(self.school, self.session)["sessions"])

    def test_foreign_school_session_and_term_are_not_accessible(self):
        other_session = models.AcademicSession(school_id=self.other_school.id, name="2026/2027")
        self.session.add(other_session)
        self.session.flush()
        other_term = models.AcademicTerm(
            school_id=self.other_school.id,
            session_id=other_session.id,
            name="First Term",
        )
        self.session.add(other_term)
        self.session.commit()

        with self.assertRaises(main.HTTPException) as session_error:
            main.update_school_academic_session(
                other_session.id,
                schemas.SchoolAcademicSessionWrite(name="Changed"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(session_error.exception.status_code, 404)

        with self.assertRaises(main.HTTPException) as term_error:
            main.update_school_academic_term(
                other_term.id,
                schemas.SchoolAcademicTermWrite(name="Changed"),
                current_user=self.admin,
                db=self.session,
            )
        self.assertEqual(term_error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
