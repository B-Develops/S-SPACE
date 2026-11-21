import unittest
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import models
import schemas


class TeacherInvitationTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        main.engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.Base.metadata.create_all(bind=self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.admin, self.school = self.create_school_admin("admin@example.com", "North School")
        self.other_admin, self.other_school = self.create_school_admin("other@example.com", "South School")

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

    def invite(self, email="teacher@example.com", admin=None):
        return main.invite_staff(
            schemas.StaffInvitationCreate(email=email),
            current_user=admin or self.admin,
            db=self.session,
        )

    def accept_new_teacher(self, token, email="teacher@example.com"):
        return main.accept_staff_invitation(
            schemas.StaffInvitationAccept(
                token=token,
                first_name="Taylor",
                last_name="Teacher",
                password="A-secure-teacher-password",
                confirm_password="A-secure-teacher-password",
            ),
            current_user=None,
            db=self.session,
        )

    def test_invite_is_school_scoped_pending_and_token_is_only_returned_once(self):
        result = self.invite("Teacher@Example.com")
        self.assertEqual(result["email"], "teacher@example.com")
        invitation = self.session.query(models.Invitation).filter_by(id=result["invitation_id"]).one()
        self.assertNotEqual(invitation.token, result["token"])
        self.assertEqual(invitation.token, main._teacher_invitation_digest(result["token"]))
        self.assertEqual(invitation.role.name, "teacher")
        self.assertEqual(invitation.school_id, self.school.id)

        school_records = main.list_school_teachers(self.admin, self.session)
        self.assertEqual([row["email"] for row in school_records["pending"]], ["teacher@example.com"])
        self.assertEqual(school_records["pending"][0]["created_at"], invitation.created_at)
        self.assertEqual(school_records["registered"], [])
        self.assertNotIn("token", school_records["pending"][0])
        self.assertEqual(main.list_school_teachers(self.other_admin, self.session)["pending"], [])

    def test_invite_requires_school_admin_and_refuses_duplicate_pending_invites(self):
        teacher = models.User(
            email="staff@example.com",
            password_hash="unused",
            first_name="Sandy",
            last_name="Staff",
            role="teacher",
        )
        teacher_role = models.Role(name="teacher", school_id=self.school.id)
        self.session.add_all([teacher, teacher_role])
        self.session.flush()
        self.session.add(models.SchoolMembership(
            user_id=teacher.id,
            school_id=self.school.id,
            role_id=teacher_role.id,
            is_active=True,
        ))
        self.session.commit()

        with self.assertRaises(main.HTTPException) as raised:
            self.invite("new@example.com", admin=teacher)
        self.assertEqual(raised.exception.status_code, 403)
        with self.assertRaises(main.HTTPException) as raised:
            self.invite("ADMIN@example.com")
        self.assertEqual(raised.exception.status_code, 409)

        self.invite()
        with self.assertRaises(main.HTTPException) as raised:
            self.invite("TEACHER@example.com")
        self.assertEqual(raised.exception.status_code, 409)

    def test_pending_invitation_rotation_replaces_token_and_extends_expiration(self):
        created = self.invite()
        invitation = self.session.query(models.Invitation).filter_by(id=created["invitation_id"]).one()
        previous_expiration = invitation.expires_at

        rotated = main.rotate_staff_invitation(created["invitation_id"], self.admin, self.session)

        self.assertEqual(rotated["invitation_id"], created["invitation_id"])
        self.assertNotEqual(rotated["token"], created["token"])
        self.session.refresh(invitation)
        self.assertEqual(invitation.token, main._teacher_invitation_digest(rotated["token"]))
        self.assertNotEqual(invitation.token, main._teacher_invitation_digest(created["token"]))
        self.assertGreater(invitation.expires_at, previous_expiration)
        self.assertGreater(invitation.expires_at, datetime.utcnow() + timedelta(days=6))
        pending = main.list_school_teachers(self.admin, self.session)["pending"][0]
        self.assertNotIn("token", pending)
        with self.assertRaises(main.HTTPException) as raised:
            main.preview_staff_invitation(schemas.StaffInvitationPreview(token=created["token"]), self.session)
        self.assertEqual(raised.exception.status_code, 404)
        self.assertEqual(
            main.preview_staff_invitation(
                schemas.StaffInvitationPreview(token=rotated["token"]),
                self.session,
            )["email"],
            "teacher@example.com",
        )

    def test_invitation_rotation_cannot_cross_school_boundaries(self):
        created = self.invite()
        invitation = self.session.query(models.Invitation).filter_by(id=created["invitation_id"]).one()
        original_digest = invitation.token

        with self.assertRaises(main.HTTPException) as raised:
            main.rotate_staff_invitation(created["invitation_id"], self.other_admin, self.session)

        self.assertEqual(raised.exception.status_code, 404)
        self.session.refresh(invitation)
        self.assertEqual(invitation.token, original_digest)

    def test_only_teacher_invitations_can_be_rotated(self):
        non_teacher_role = models.Role(name="school_admin", school_id=self.school.id)
        self.session.add(non_teacher_role)
        self.session.flush()
        invitation = models.Invitation(
            school_id=self.school.id,
            email="admin-invite@example.com",
            role_id=non_teacher_role.id,
            invited_by=self.admin.id,
            token=main._teacher_invitation_digest("a" * 40),
            expires_at=datetime.utcnow() + timedelta(days=7),
            status="pending",
        )
        self.session.add(invitation)
        self.session.commit()

        with self.assertRaises(main.HTTPException) as raised:
            main.rotate_staff_invitation(invitation.id, self.admin, self.session)

        self.assertEqual(raised.exception.status_code, 404)

    def test_revoked_accepted_and_expired_invitations_cannot_be_rotated(self):
        revoked = self.invite("revoked@example.com")
        main.revoke_staff_invitation(revoked["invitation_id"], self.admin, self.session)
        with self.assertRaises(main.HTTPException) as raised:
            main.rotate_staff_invitation(revoked["invitation_id"], self.admin, self.session)
        self.assertEqual(raised.exception.status_code, 409)

        accepted = self.invite("accepted@example.com")
        self.accept_new_teacher(accepted["token"], email="accepted@example.com")
        with self.assertRaises(main.HTTPException) as raised:
            main.rotate_staff_invitation(accepted["invitation_id"], self.admin, self.session)
        self.assertEqual(raised.exception.status_code, 409)

        expired = self.invite("expired@example.com")
        invitation = self.session.query(models.Invitation).filter_by(id=expired["invitation_id"]).one()
        invitation.expires_at = datetime.utcnow() - timedelta(seconds=1)
        self.session.commit()
        with self.assertRaises(main.HTTPException) as raised:
            main.rotate_staff_invitation(expired["invitation_id"], self.admin, self.session)
        self.assertEqual(raised.exception.status_code, 409)
        self.session.refresh(invitation)
        self.assertEqual(invitation.status, "expired")

    def test_invitation_activation_creates_teacher_account_and_active_membership(self):
        result = self.invite()
        preview = main.preview_staff_invitation(schemas.StaffInvitationPreview(token=result["token"]), self.session)
        self.assertEqual(preview["school_name"], self.school.name)
        accepted = self.accept_new_teacher(result["token"])
        self.assertEqual(accepted["email"], "teacher@example.com")

        user = self.session.query(models.User).filter_by(email="teacher@example.com").one()
        self.assertTrue(main.auth.verify_password("A-secure-teacher-password", user.password_hash))
        membership = self.session.query(models.SchoolMembership).filter_by(
            user_id=user.id,
            school_id=self.school.id,
        ).one()
        self.assertTrue(membership.is_active)
        self.assertEqual(membership.role.name, "teacher")
        self.assertEqual(membership.invited_by, self.admin.id)
        self.assertIsNotNone(membership.joined_at)

        records = main.list_school_teachers(self.admin, self.session)
        self.assertEqual(records["pending"], [])
        self.assertEqual(records["registered"][0]["email"], user.email)
        with self.assertRaises(main.HTTPException) as raised:
            self.accept_new_teacher(result["token"])
        self.assertEqual(raised.exception.status_code, 404)

    def test_existing_account_must_authenticate_as_invited_email(self):
        result = self.invite()
        teacher = models.User(
            email="teacher@example.com",
            password_hash="unused",
            first_name="Taylor",
            last_name="Teacher",
            phone="+2348012345678",
            role="teacher",
        )
        other_user = models.User(
            email="someone-else@example.com",
            password_hash="unused",
            first_name="Other",
            last_name="Person",
            role="teacher",
        )
        self.session.add_all([teacher, other_user])
        self.session.commit()
        payload = schemas.StaffInvitationAccept(token=result["token"])

        with self.assertRaises(main.HTTPException) as raised:
            main.accept_staff_invitation(payload, None, self.session)
        self.assertEqual(raised.exception.status_code, 409)
        with self.assertRaises(main.HTTPException) as raised:
            main.accept_staff_invitation(payload, other_user, self.session)
        self.assertEqual(raised.exception.status_code, 409)

        accepted = main.accept_staff_invitation(payload, teacher, self.session)
        self.assertEqual(accepted["email"], teacher.email)
        self.assertEqual(self.session.query(models.User).filter_by(email=teacher.email).count(), 1)
        records = main.list_school_teachers(self.admin, self.session)
        self.assertEqual(records["registered"][0]["phone"], teacher.phone)
        membership = self.session.query(models.SchoolMembership).filter_by(
            user_id=teacher.id,
            school_id=self.school.id,
        ).one()
        self.assertTrue(membership.is_active)

    def test_revoked_and_expired_invites_cannot_be_activated(self):
        revoked = self.invite("revoked@example.com")
        main.revoke_staff_invitation(revoked["invitation_id"], self.admin, self.session)
        with self.assertRaises(main.HTTPException) as raised:
            main.preview_staff_invitation(schemas.StaffInvitationPreview(token=revoked["token"]), self.session)
        self.assertEqual(raised.exception.status_code, 404)

        expired = self.invite("expired@example.com")
        invitation = self.session.query(models.Invitation).filter_by(id=expired["invitation_id"]).one()
        invitation.expires_at = datetime.utcnow() - timedelta(seconds=1)
        self.session.commit()
        with self.assertRaises(main.HTTPException) as raised:
            main.preview_staff_invitation(schemas.StaffInvitationPreview(token=expired["token"]), self.session)
        self.assertEqual(raised.exception.status_code, 410)
        self.session.refresh(invitation)
        self.assertEqual(invitation.status, "expired")

    def test_legacy_plaintext_invitation_tokens_are_not_listed_or_accepted(self):
        created = self.invite("legacy@example.com")
        invitation = self.session.query(models.Invitation).filter_by(id=created["invitation_id"]).one()
        invitation.token = "legacy-plaintext-token-from-before-hardening"
        self.session.commit()

        self.assertEqual(main.list_school_teachers(self.admin, self.session)["pending"], [])
        self.session.refresh(invitation)
        self.assertEqual(invitation.status, "revoked")
        with self.assertRaises(main.HTTPException) as raised:
            main.preview_staff_invitation(
                schemas.StaffInvitationPreview(token="legacy-plaintext-token-from-before-hardening"),
                self.session,
            )
        self.assertEqual(raised.exception.status_code, 404)

    def test_invitation_creation_and_revocation_cannot_cross_school_boundaries(self):
        invitation = self.invite()
        with self.assertRaises(main.HTTPException) as raised:
            main.revoke_staff_invitation(invitation["invitation_id"], self.other_admin, self.session)
        self.assertEqual(raised.exception.status_code, 404)
        self.assertEqual(main.list_school_teachers(self.admin, self.session)["pending"][0]["email"], "teacher@example.com")


if __name__ == "__main__":
    unittest.main()
