#!/usr/bin/env python3
"""
Generate the complete models.py file for Phase 1.
"""

content = '''"""
Phase 1: Multi-tenant database models for LMS School Registration System.
Uses SQLite for development (PostgreSQL for production).
"""

from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Boolean, Enum
from sqlalchemy.orm import relationship
from database import Base
import uuid


def generate_uuid():
    return str(uuid.uuid4())


# Identity and Authentication
class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=generate_uuid)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    phone = Column(String(20), nullable=True)
    email_verified = Column(Boolean, default=False)
    email_verification_token = Column(String(255), nullable=True)
    password_reset_token = Column(String(255), nullable=True)
    password_reset_expires = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)
    last_login = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    platform_roles = relationship("PlatformUserRole", back_populates="user")
    school_memberships = relationship("SchoolMembership", back_populates="user")


class PlatformRole(Base):
    __tablename__ = "platform_roles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user_roles = relationship("PlatformUserRole", back_populates="role")


class PlatformUserRole(Base):
    __tablename__ = "platform_user_roles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    role_id = Column(Integer, ForeignKey("platform_roles.id"), nullable=False)
    assigned_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="platform_roles")
    role = relationship("PlatformRole", back_populates="user_roles")


# School Management
class School(Base):
    __tablename__ = "schools"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(200), nullable=False)
    school_type = Column(String(50), nullable=False)  # primary, secondary, both
    ownership_type = Column(String(20), nullable=False)  # private, public
    registration_number = Column(String(100), nullable=True)
    school_email = Column(String(255), nullable=True)
    school_phone = Column(String(20), nullable=True)
    website = Column(String(255), nullable=True)
    logo_url = Column(String(500), nullable=True)
    status = Column(String(20), default="pending")  # pending, active, suspended
    is_operational = Column(Boolean, default=False)
    subscription_status = Column(String(20), default="none")  # none, pending, active, past_due, suspended, cancelled, expired
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    members = relationship("SchoolMembership", back_populates="school")
    locations = relationship("SchoolLocation", back_populates="school")
    applications = relationship("SchoolApplication", back_populates="school")
    sessions = relationship("AcademicSession", back_populates="school")
    terms = relationship("AcademicTerm", back_populates="school")
    levels = relationship("EducationalLevel", back_populates="school")
    classes = relationship("Class", back_populates="school")
    subjects = relationship("Subject", back_populates="school")
    subscriptions = relationship("Subscription", back_populates="school")
    settings = relationship("SchoolSetting", back_populates="school")


class SchoolLocation(Base):
    __tablename__ = "school_locations"

    id = Column(String, primary_key=True, default=generate_uuid)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False)
    country = Column(String(100), nullable=False)
    state = Column(String(100), nullable=False)
    lga = Column(String(100), nullable=False)  # Local Government Area
    city = Column(String(100), nullable=False)
    address = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    school = relationship("School", back_populates="locations")


class SchoolMembership(Base):
    __tablename__ = "school_memberships"

    id = Column(String, primary_key=True, default=generate_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    school_id = Column(String, ForeignKey("schools.id"), nullable=False)
    role_id = Column(String, ForeignKey("roles.id"), nullable=False)
    is_active = Column(Boolean, default=True)
    invited_by = Column(String, ForeignKey("users.id"), nullable=True)
    invitation_token = Column(String(255), nullable=True)
    invitation_expires = Column(DateTime, nullable=True)
    joined_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="school_memberships")
    school = relationship("School", back_populates="members")
    role = relationship("Role", back_populates="memberships")