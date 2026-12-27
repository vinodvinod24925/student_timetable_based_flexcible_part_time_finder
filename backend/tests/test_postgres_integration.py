"""Opt-in PostgreSQL persistence and constraint smoke test.

Requires STUDENTFLEX_POSTGRES_TEST_URL to point at a disposable database named ``*_test``
or a dedicated Supabase test project identified by STUDENTFLEX_POSTGRES_TEST_PROJECT_REF.
The test does not migrate or drop the schema.
"""
import os
import re
import uuid
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.engine import make_url

from app import models

POSTGRES_URL=os.getenv("STUDENTFLEX_POSTGRES_TEST_URL")
POSTGRES_TEST_PROJECT_REF=os.getenv("STUDENTFLEX_POSTGRES_TEST_PROJECT_REF")

def validate_postgres_test_url(raw, expected_project_ref=None):
    url=make_url(raw)
    if not url.drivername.startswith("postgresql"):
        raise ValueError("Test URL must use PostgreSQL")
    if (url.database or "").lower().endswith("_test"):
        return url

    # Supabase uses the database name ``postgres`` even for isolated projects.
    # In that case, require the expected project ref to appear in either the
    # direct host (db.<ref>.supabase.co) or the pooler username (postgres.<ref>).
    # This keeps the existing *_test guard while allowing an explicitly
    # identified, dedicated Supabase test project.
    project_ref=(expected_project_ref or "").strip().lower()
    if not project_ref:
        raise ValueError("Test database name must end in _test unless the dedicated Supabase project ref is configured")
    if not re.fullmatch(r"[a-z0-9]{20}", project_ref):
        raise ValueError("Supabase test project ref must be a 20-character project identifier")
    identity=f"{url.host or ''} {url.username or ''}".lower()
    if project_ref not in identity:
        raise ValueError("PostgreSQL URL does not identify the configured Supabase test project")
    return url

def test_postgres_test_url_guard_rejects_sqlite_and_non_test_database():
    with pytest.raises(ValueError,match="must use PostgreSQL"):
        validate_postgres_test_url("sqlite:///./studentflex.db")
    with pytest.raises(ValueError,match="must end in _test"):
        validate_postgres_test_url("postgresql+psycopg://user:password@localhost:5432/studentflex")

def test_postgres_test_url_guard_accepts_dedicated_database():
    url=validate_postgres_test_url("postgresql+psycopg://user:password@localhost:5432/studentflex_test")
    assert url.database=="studentflex_test"

def test_postgres_test_url_guard_accepts_only_expected_supabase_project():
    project_ref="abcdefghijklmnopqrst"
    url=validate_postgres_test_url(
        f"postgresql+psycopg://postgres.{project_ref}:password@db.{project_ref}.supabase.co:5432/postgres",
        expected_project_ref=project_ref,
    )
    assert url.database=="postgres"
    with pytest.raises(ValueError,match="does not identify"):
        validate_postgres_test_url(
            "postgresql+psycopg://postgres.bcdefghijklmnopqrstu@db.bcdefghijklmnopqrstu.supabase.co:5432/postgres",
            expected_project_ref=project_ref,
        )

@pytest.mark.skipif(not POSTGRES_URL,reason="Set STUDENTFLEX_POSTGRES_TEST_URL to an isolated PostgreSQL *_test database or identified Supabase test project")
def test_postgres_student_employer_vacancy_application_persist_and_enforce_foreign_keys():
    url=validate_postgres_test_url(POSTGRES_URL,POSTGRES_TEST_PROJECT_REF)
    engine=create_engine(url,pool_pre_ping=True)
    suffix=uuid.uuid4().hex
    student_email=f"student-{suffix}@example.com"
    employer_email=f"employer-{suffix}@example.com"
    user_ids=[]; job_id=None
    try:
        with Session(engine) as db:
            student=models.User(email=student_email,password_hash="test-only",role="student")
            employer_user=models.User(email=employer_email,password_hash="test-only",role="employer")
            db.add_all([student,employer_user]); db.flush(); user_ids=[student.id,employer_user.id]
            profile=models.StudentProfile(user_id=student.id,name="Synthetic PostgreSQL Student")
            employer=models.Employer(user_id=employer_user.id,name="Synthetic PostgreSQL Employer")
            db.add_all([profile,employer]); db.flush()
            job=models.Job(employer_id=employer.id,title="Synthetic Test Vacancy",description="Test-only vacancy",category="retail",work_mode="offline",source_url="https://example.com/test-vacancy",status="employer_submitted",active=True)
            db.add(job); db.flush(); job_id=job.id
            application=models.JobApplication(user_id=student.id,job_id=job.id,status="saved")
            db.add(application); db.commit()
            app_id=application.id; profile_id=profile.id; employer_id=employer.id

        # A fresh engine verifies persistence beyond the previous connection pool.
        # A real API-process restart still needs the documented live acceptance step.
        engine.dispose()
        reopened=create_engine(url,pool_pre_ping=True)
        try:
            with Session(reopened) as db:
                student=db.scalar(select(models.User).where(models.User.email==student_email))
                employer_user=db.scalar(select(models.User).where(models.User.email==employer_email))
                assert student is not None and employer_user is not None
                profile=db.scalar(select(models.StudentProfile).where(models.StudentProfile.id==profile_id))
                employer=db.scalar(select(models.Employer).where(models.Employer.id==employer_id))
                job=db.scalar(select(models.Job).where(models.Job.id==job_id))
                application=db.scalar(select(models.JobApplication).where(models.JobApplication.user_id==student.id,models.JobApplication.job_id==job_id))
                assert profile and profile.user_id==student.id
                assert employer and employer.user_id==employer_user.id
                assert job and job.employer_id==employer.id
                assert application and application.status=="saved"
                db.add(models.JobApplication(user_id=2_000_000_000,job_id=job_id,status="saved"))
                with pytest.raises(IntegrityError): db.commit()
                db.rollback()
                db.query(models.JobApplication).filter(models.JobApplication.user_id==student.id).delete()
                db.query(models.Job).filter(models.Job.id==job_id).delete()
                db.query(models.StudentProfile).filter(models.StudentProfile.id==profile_id).delete()
                db.query(models.Employer).filter(models.Employer.id==employer_id).delete()
                db.query(models.User).filter(models.User.id.in_(user_ids)).delete(synchronize_session=False)
                db.commit()
        finally:
            reopened.dispose()
    finally:
        engine.dispose()
