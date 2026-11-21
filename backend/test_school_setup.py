import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import models


class SchoolSetupLevelReadinessTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        main.engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def school(self, school_type):
        school = models.School(
            name="Example School",
            school_type=school_type,
            ownership_type="private",
            status="approved",
        )
        self.session.add(school)
        self.session.flush()
        self.session.add(models.SchoolLocation(
            school_id=school.id,
            country="Nigeria",
            state="Lagos",
            lga="Ikeja",
            city="Ikeja",
        ))
        self.session.flush()
        return school

    def school_admin(self, school_type):
        school = self.school(school_type)
        user = models.User(
            email="admin@example.com",
            password_hash="unused",
            first_name="School",
            last_name="Admin",
            role="school",
        )
        role = models.Role(name="school_admin", school_id=school.id)
        self.session.add_all([user, role])
        self.session.flush()
        self.session.add(models.SchoolMembership(
            user_id=user.id,
            school_id=school.id,
            role_id=role.id,
            is_active=True,
        ))
        self.session.flush()
        return user, school

    def add_level(self, school, level_type):
        self.session.add(models.EducationalLevel(
            school_id=school.id,
            name=level_type.title() + " 1",
            level_type=level_type,
        ))
        self.session.flush()

    def test_primary_school_requires_primary_levels_only(self):
        school = self.school("primary")
        self.assertEqual(main._school_setup_requirements(school)["required_level_types"], ["primary"])
        self.add_level(school, "secondary")
        self.assertFalse(main._school_setup_tasks(school, self.session)["levels"])
        self.add_level(school, "primary")
        self.assertTrue(main._school_setup_tasks(school, self.session)["levels"])

    def test_secondary_school_requires_secondary_levels_only(self):
        school = self.school("secondary")
        self.assertEqual(main._school_setup_requirements(school)["required_level_types"], ["secondary"])
        self.add_level(school, "primary")
        self.assertFalse(main._school_setup_tasks(school, self.session)["levels"])
        self.add_level(school, "secondary")
        self.assertTrue(main._school_setup_tasks(school, self.session)["levels"])

    def test_both_school_requires_both_level_types(self):
        school = self.school("both")
        self.assertEqual(main._school_setup_requirements(school)["required_level_types"], ["primary", "secondary"])
        self.add_level(school, "primary")
        self.assertFalse(main._school_setup_tasks(school, self.session)["levels"])
        self.add_level(school, "secondary")
        self.assertTrue(main._school_setup_tasks(school, self.session)["levels"])

    def test_untyped_legacy_levels_do_not_satisfy_type_readiness(self):
        school = self.school("primary")
        self.session.add(models.EducationalLevel(
            school_id=school.id,
            name="Grade 1",
            level_type=None,
        ))
        self.session.flush()
        self.assertFalse(main._school_setup_tasks(school, self.session)["levels"])

    def test_setup_endpoint_rejects_levels_outside_selected_type(self):
        user, school = self.school_admin("primary")
        with self.assertRaises(main.HTTPException) as raised:
            main.create_school_setup_item(
                "level",
                main.schemas.SchoolSetupItemCreate(name="Secondary 1", level_type="secondary"),
                current_user=user,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(school.levels, [])

    def test_both_school_setup_endpoint_accepts_each_required_type(self):
        user, school = self.school_admin("both")
        for level_type in ("primary", "secondary"):
            result = main.create_school_setup_item(
                "level",
                main.schemas.SchoolSetupItemCreate(
                    name=level_type.title() + " 1",
                    level_type=level_type,
                ),
                current_user=user,
                db=self.session,
            )
        self.assertTrue(result["tasks"]["levels"])
        self.assertEqual(len(school.levels), 2)

    def test_existing_untyped_level_can_be_classified_without_replacement(self):
        user, school = self.school_admin("primary")
        level = models.EducationalLevel(
            school_id=school.id,
            name="Grade One",
            level_type=None,
        )
        self.session.add(level)
        self.session.flush()
        result = main.update_school_level_type(
            level.id,
            main.schemas.SchoolLevelTypeUpdate(level_type="primary"),
            current_user=user,
            db=self.session,
        )
        self.assertTrue(result["tasks"]["levels"])
        self.assertEqual(level.name, "Grade One")
        self.assertEqual(level.level_type, "primary")

    def test_changing_school_type_preserves_existing_levels(self):
        user, school = self.school_admin("primary")
        self.add_level(school, "primary")
        result = main.update_school_profile(
            main.schemas.SchoolProfileUpdate(
                name=school.name,
                school_type="both",
                ownership_type="private",
                country="Nigeria",
                state="Lagos",
                lga="Ikeja",
                city="Ikeja",
            ),
            current_user=user,
            db=self.session,
        )
        self.assertEqual(school.school_type, "both")
        self.assertEqual(len(school.levels), 1)
        self.assertEqual(school.levels[0].level_type, "primary")
        self.assertFalse(result["tasks"]["levels"])

    def test_legacy_level_endpoint_infers_single_school_type(self):
        user, school = self.school_admin("secondary")
        result = main.create_level(
            name="Secondary 2",
            school_id=school.id,
            current_user=user,
            db=self.session,
        )
        level = self.session.query(models.EducationalLevel).filter_by(id=result["id"]).one()
        self.assertEqual(level.level_type, "secondary")

    def test_class_setup_rejects_out_of_scope_level(self):
        user, school = self.school_admin("primary")
        level = models.EducationalLevel(
            school_id=school.id,
            name="Secondary 1",
            level_type="secondary",
        )
        self.session.add(level)
        self.session.flush()
        with self.assertRaises(main.HTTPException) as raised:
            main.create_school_setup_item(
                "class",
                main.schemas.SchoolSetupItemCreate(name="Class A", level_id=level.id),
                current_user=user,
                db=self.session,
            )
        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(school.classes, [])


if __name__ == "__main__":
    unittest.main()
