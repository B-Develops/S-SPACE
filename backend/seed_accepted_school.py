"""Create a reusable accepted-school account for local UI testing."""

from datetime import datetime

import auth
import models
from database import SessionLocal, engine


DEMO_EMAIL = "maplegrove.admin.demo@example.com"
DEMO_PASSWORD = "MapleGroveDemo2026!"
DEMO_SCHOOL_NAME = "Maple Grove Demo Academy"
DEMO_APPLICATION_REFERENCE = "APP-DEMO-MAPLE-001"


def seed_accepted_school():
    models.Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == DEMO_EMAIL).first()
        if not user:
            user = models.User(
                email=DEMO_EMAIL,
                first_name="Jamie",
                last_name="Demo",
                role="school",
                email_verified=True,
                password_hash=auth.hash_password(DEMO_PASSWORD),
            )
            db.add(user)
            db.flush()
        else:
            user.first_name = "Jamie"
            user.last_name = "Demo"
            user.role = "school"
            user.email_verified = True
            user.password_hash = auth.hash_password(DEMO_PASSWORD)

        school = db.query(models.School).filter(models.School.name == DEMO_SCHOOL_NAME).first()
        if not school:
            school = models.School(
                name=DEMO_SCHOOL_NAME,
                school_type="both",
                ownership_type="private",
                status="approved",
            )
            db.add(school)
            db.flush()
        else:
            school.school_type = "both"
            school.ownership_type = "private"
            school.status = "approved"

        school.registration_number = "DEMO-2026-001"
        school.school_email = "office@maplegrove.example"
        school.school_phone = "+1 202-555-0147"
        school.is_operational = False

        location = db.query(models.SchoolLocation).filter(
            models.SchoolLocation.school_id == school.id
        ).first()
        if not location:
            location = models.SchoolLocation(
                school_id=school.id,
                country="Nigeria",
                state="Lagos",
                lga="Ikeja",
                city="Ikeja",
                address="12 Example Crescent",
            )
            db.add(location)
        else:
            location.country = "Nigeria"
            location.state = "Lagos"
            location.lga = "Ikeja"
            location.city = "Ikeja"
            location.address = "12 Example Crescent"

        application = db.query(models.SchoolApplication).filter(
            models.SchoolApplication.application_reference == DEMO_APPLICATION_REFERENCE
        ).first()
        if not application:
            application = models.SchoolApplication(
                school_id=school.id,
                applicant_user_id=user.id,
                application_reference=DEMO_APPLICATION_REFERENCE,
                status="approved",
                submitted_at=datetime.utcnow(),
                reviewed_at=datetime.utcnow(),
            )
            db.add(application)
        else:
            application.school_id = school.id
            application.applicant_user_id = user.id
            application.status = "approved"

        role = db.query(models.Role).filter(
            models.Role.name == "school_admin",
            models.Role.school_id == school.id,
        ).first()
        if not role:
            role = models.Role(name="school_admin", school_id=school.id)
            db.add(role)
            db.flush()

        membership = db.query(models.SchoolMembership).filter(
            models.SchoolMembership.user_id == user.id,
            models.SchoolMembership.school_id == school.id,
        ).first()
        if not membership:
            membership = models.SchoolMembership(
                user_id=user.id,
                school_id=school.id,
                role_id=role.id,
                is_active=True,
                joined_at=datetime.utcnow(),
            )
            db.add(membership)
        else:
            membership.role_id = role.id
            membership.is_active = True
            membership.joined_at = membership.joined_at or datetime.utcnow()

        db.commit()
        print("Accepted-school demo account is ready.")
        print(f"Email: {DEMO_EMAIL}")
        print(f"Password: {DEMO_PASSWORD}")
        print(f"School: {DEMO_SCHOOL_NAME}")
        print(f"Application reference: {DEMO_APPLICATION_REFERENCE}")
    finally:
        db.close()


if __name__ == "__main__":
    seed_accepted_school()
