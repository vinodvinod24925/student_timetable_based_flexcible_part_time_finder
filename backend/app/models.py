"""Persistence models for StudentFlex student, employer and CWD records."""
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base

def now(): return datetime.now(timezone.utc)

class TimestampMixin:
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,nullable=False)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now,nullable=False)

class User(TimestampMixin,Base):
    __tablename__="users"
    id: Mapped[int]=mapped_column(primary_key=True)
    email: Mapped[str]=mapped_column(String(320),unique=True,index=True,nullable=False)
    password_hash: Mapped[str]=mapped_column(String(255),nullable=False)
    role: Mapped[str]=mapped_column(String(20),default="student",nullable=False,index=True)
    is_active: Mapped[bool]=mapped_column(Boolean,default=True,nullable=False)
    token_version: Mapped[int]=mapped_column(Integer,default=0,nullable=False)
    profile: Mapped["StudentProfile|None"]=relationship(back_populates="user",cascade="all, delete-orphan",uselist=False)

class College(TimestampMixin,Base):
    __tablename__="colleges"
    id: Mapped[int]=mapped_column(primary_key=True)
    name: Mapped[str]=mapped_column(String(250),index=True,nullable=False)
    location: Mapped[str|None]=mapped_column(String(400))

class StudentProfile(TimestampMixin,Base):
    __tablename__="student_profiles"
    id: Mapped[int]=mapped_column(primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE"),unique=True,index=True)
    name: Mapped[str|None]=mapped_column(String(200)); course: Mapped[str|None]=mapped_column(String(200)); year: Mapped[int|None]=mapped_column(Integer)
    college_id: Mapped[int|None]=mapped_column(ForeignKey("colleges.id",ondelete="SET NULL"))
    locality: Mapped[str|None]=mapped_column(String(300)); precise_location_consent: Mapped[bool]=mapped_column(Boolean,default=False,nullable=False)
    work_experience: Mapped[str|None]=mapped_column(Text)
    work_mode: Mapped[str]=mapped_column(String(20),default="both",nullable=False); min_hourly_pay: Mapped[float|None]=mapped_column(Float)
    max_commute_km: Mapped[float]=mapped_column(Float,default=5,nullable=False); max_commute_minutes: Mapped[int]=mapped_column(Integer,default=45,nullable=False); max_weekly_hours: Mapped[float]=mapped_column(Float,default=20,nullable=False)
    user: Mapped[User]=relationship(back_populates="profile")
    college: Mapped["College|None"]=relationship()
    skills: Mapped[list["StudentSkill"]]=relationship(cascade="all, delete-orphan")
    preferences: Mapped[list["StudentPreference"]]=relationship(cascade="all, delete-orphan")

class StudentSkill(TimestampMixin,Base):
    __tablename__="student_skills"; __table_args__=(UniqueConstraint("profile_id","skill"),)
    id: Mapped[int]=mapped_column(primary_key=True); profile_id: Mapped[int]=mapped_column(ForeignKey("student_profiles.id",ondelete="CASCADE"),index=True); skill: Mapped[str]=mapped_column(String(100),nullable=False)

class Timetable(TimestampMixin,Base):
    __tablename__="timetables"
    id: Mapped[int]=mapped_column(primary_key=True); profile_id: Mapped[int]=mapped_column(ForeignKey("student_profiles.id",ondelete="CASCADE"),index=True); title: Mapped[str]=mapped_column(String(200),default="Weekly timetable"); confirmed: Mapped[bool]=mapped_column(Boolean,default=False,nullable=False); source_filename: Mapped[str|None]=mapped_column(String(300))
    events: Mapped[list["TimetableEvent"]]=relationship(cascade="all, delete-orphan")

class TimetableEvent(TimestampMixin,Base):
    __tablename__="timetable_events"; __table_args__=(Index("ix_event_profile_day", "timetable_id","day"),)
    id: Mapped[int]=mapped_column(primary_key=True); timetable_id: Mapped[int]=mapped_column(ForeignKey("timetables.id",ondelete="CASCADE")); day: Mapped[int]=mapped_column(Integer); start: Mapped[str]=mapped_column(String(5)); end: Mapped[str]=mapped_column(String(5)); subject: Mapped[str]=mapped_column(String(200)); location: Mapped[str|None]=mapped_column(String(200))

class AvailabilitySlot(TimestampMixin,Base):
    __tablename__="availability_slots"; __table_args__=(Index("ix_availability_profile_day", "profile_id","day"),)
    id: Mapped[int]=mapped_column(primary_key=True); profile_id: Mapped[int]=mapped_column(ForeignKey("student_profiles.id",ondelete="CASCADE")); day: Mapped[int]=mapped_column(Integer); start: Mapped[str]=mapped_column(String(5)); end: Mapped[str]=mapped_column(String(5)); kind: Mapped[str]=mapped_column(String(20),default="available")

class StudentPreference(TimestampMixin,Base):
    __tablename__="student_preferences"; __table_args__=(UniqueConstraint("profile_id","key"),)
    id: Mapped[int]=mapped_column(primary_key=True); profile_id: Mapped[int]=mapped_column(ForeignKey("student_profiles.id",ondelete="CASCADE")); key: Mapped[str]=mapped_column(String(80)); value: Mapped[str]=mapped_column(String(300))

class Employer(TimestampMixin,Base):
    __tablename__="employers"
    id: Mapped[int]=mapped_column(primary_key=True); user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE"),unique=True,index=True); name: Mapped[str]=mapped_column(String(250)); verified: Mapped[bool]=mapped_column(Boolean,default=False,nullable=False)

class Business(TimestampMixin,Base):
    __tablename__="businesses"
    id: Mapped[int]=mapped_column(primary_key=True); employer_id: Mapped[int|None]=mapped_column(ForeignKey("employers.id",ondelete="SET NULL")); name: Mapped[str]=mapped_column(String(250)); category: Mapped[str]=mapped_column(String(100)); address: Mapped[str|None]=mapped_column(String(500)); source_url: Mapped[str|None]=mapped_column(String(1000)); vacancy_confirmed: Mapped[bool]=mapped_column(Boolean,default=False,nullable=False)

class Job(TimestampMixin,Base):
    __tablename__="jobs"
    id: Mapped[int]=mapped_column(primary_key=True); employer_id: Mapped[int|None]=mapped_column(ForeignKey("employers.id",ondelete="SET NULL")); business_id: Mapped[int|None]=mapped_column(ForeignKey("businesses.id",ondelete="SET NULL")); title: Mapped[str]=mapped_column(String(250)); description: Mapped[str]=mapped_column(Text,default=""); category: Mapped[str]=mapped_column(String(100)); work_mode: Mapped[str]=mapped_column(String(20)); hourly_pay: Mapped[float|None]=mapped_column(Float); source_url: Mapped[str]=mapped_column(String(1000)); status: Mapped[str]=mapped_column(String(30),default="employer_submitted"); active: Mapped[bool]=mapped_column(Boolean,default=True); commute_minutes: Mapped[int|None]=mapped_column(Integer); commute_distance_km: Mapped[float|None]=mapped_column(Float); required_skills_json: Mapped[str]=mapped_column(Text,default="[]"); payment_period: Mapped[str|None]=mapped_column(String(30)); last_checked_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    shifts: Mapped[list["JobShift"]]=relationship(cascade="all, delete-orphan")

class JobShift(TimestampMixin,Base):
    __tablename__="job_shifts"
    id: Mapped[int]=mapped_column(primary_key=True); job_id: Mapped[int]=mapped_column(ForeignKey("jobs.id",ondelete="CASCADE"),index=True); day: Mapped[int]=mapped_column(Integer); start: Mapped[str]=mapped_column(String(5)); end: Mapped[str]=mapped_column(String(5)); min_age: Mapped[int|None]=mapped_column(Integer)

class JobApplication(TimestampMixin,Base):
    __tablename__="job_applications"; __table_args__=(UniqueConstraint("user_id","job_id"),Index("ix_application_owner", "user_id","status"),)
    id: Mapped[int]=mapped_column(primary_key=True); user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE")); job_id: Mapped[int]=mapped_column(ForeignKey("jobs.id",ondelete="CASCADE")); status: Mapped[str]=mapped_column(String(30),default="saved"); notes: Mapped[str|None]=mapped_column(Text)

class SavedJob(TimestampMixin,Base):
    __tablename__="saved_jobs"; __table_args__=(UniqueConstraint("user_id","job_id"),)
    id: Mapped[int]=mapped_column(primary_key=True); user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE")); job_id: Mapped[int]=mapped_column(ForeignKey("jobs.id",ondelete="CASCADE"))

class Notification(TimestampMixin,Base):
    __tablename__="notifications"
    id: Mapped[int]=mapped_column(primary_key=True); user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE"),index=True); message: Mapped[str]=mapped_column(String(500)); read: Mapped[bool]=mapped_column(Boolean,default=False)

class AgentExecution(TimestampMixin,Base):
    __tablename__="agent_executions"; __table_args__=(Index("ix_agent_workflow", "workflow_id"),)
    id: Mapped[int]=mapped_column(primary_key=True); workflow_id: Mapped[str]=mapped_column(String(36)); task_id: Mapped[str]=mapped_column(String(36),unique=True); agent_id: Mapped[str]=mapped_column(String(100)); task_type: Mapped[str]=mapped_column(String(100)); status: Mapped[str]=mapped_column(String(30)); attempt: Mapped[int]=mapped_column(Integer); duration_ms: Mapped[int|None]=mapped_column(Integer); error_json: Mapped[str|None]=mapped_column(Text)

class RefreshToken(TimestampMixin,Base):
    __tablename__="refresh_tokens"
    id: Mapped[int]=mapped_column(primary_key=True); user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE"),index=True); jti: Mapped[str]=mapped_column(String(36),unique=True,index=True); expires_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False); revoked_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True)); replaced_by: Mapped[str|None]=mapped_column(String(36))

class JobVerification(TimestampMixin,Base):
    __tablename__="job_verifications"
    id: Mapped[int]=mapped_column(primary_key=True); job_id: Mapped[int]=mapped_column(ForeignKey("jobs.id",ondelete="CASCADE"),index=True); actor_user_id: Mapped[int|None]=mapped_column(ForeignKey("users.id",ondelete="SET NULL")); status: Mapped[str]=mapped_column(String(40)); note: Mapped[str|None]=mapped_column(String(1000))

class JobReport(TimestampMixin,Base):
    __tablename__="job_reports"
    id: Mapped[int]=mapped_column(primary_key=True); job_id: Mapped[int]=mapped_column(ForeignKey("jobs.id",ondelete="CASCADE"),index=True); user_id: Mapped[int|None]=mapped_column(ForeignKey("users.id",ondelete="SET NULL")); reason: Mapped[str]=mapped_column(String(1000),nullable=False); status: Mapped[str]=mapped_column(String(30),default="open")
