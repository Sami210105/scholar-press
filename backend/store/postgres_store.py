"""
PostgreSQL session store for the Research Paper Analyser.

Replaces filesystem-based session management with Postgres for
horizontal scaling and stateless API workers.
"""

import os
import json
import uuid
from datetime import datetime
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "sqlite:///./sessions/sessions.db"  # SQLite fallback for local dev; use postgresql+psycopg2://... for production
)

try:
    from sqlalchemy import create_engine, text, Column, String, DateTime, Text, Integer
    from sqlalchemy.ext.declarative import declarative_base
    from sqlalchemy.orm import sessionmaker
    SQLALCHEMY_AVAILABLE = True
except ImportError:
    SQLALCHEMY_AVAILABLE = False

if SQLALCHEMY_AVAILABLE:
    Base = declarative_base()

    class Session(Base):
        __tablename__ = "sessions"

        id = Column(String(8), primary_key=True)
        created_at = Column(DateTime, default=datetime.utcnow)
        updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
        status = Column(String(20), default="active")  # active, processing, completed, failed
        paper_count = Column(Integer, default=0)
        chunk_count = Column(Integer, default=0)
        report_data = Column(Text, nullable=True)  # JSON serialized report
        error_message = Column(Text, nullable=True)

    class SessionOwner(Base):
        __tablename__ = "session_owners"

        session_id = Column(String(8), primary_key=True)
        digest = Column(String(64), nullable=False, index=True)

    class SessionTask(Base):
        __tablename__ = "session_tasks"

        task_id = Column(String(36), primary_key=True)
        session_id = Column(String(8), nullable=False, index=True)
        report_data = Column(Text)

    def owns_session(session_id, digest):
        with SessionLocal() as db:
            return db.query(SessionOwner).filter_by(session_id=session_id, digest=digest).first() is not None

    def register_task(session_id, task_id):
        with SessionLocal.begin() as db:
            db.add(SessionTask(session_id=session_id, task_id=task_id))

    def task_session(task_id):
        with SessionLocal() as db:
            row = db.get(SessionTask, task_id)
            return row.session_id if row else None

    def save_task_report(task_id, session_id, report):
        data = json.dumps(report)
        with SessionLocal.begin() as db:
            task = db.get(SessionTask, task_id)
            if task:
                task.report_data = data
            session = db.get(Session, session_id)
            session.report_data = data

    def invalidate_session_reports(session_id):
        with SessionLocal.begin() as db:
            session = db.get(Session, session_id)
            session.chunk_count = 0
            session.report_data = None
            db.query(SessionTask).filter_by(session_id=session_id).update({"report_data": None})

    def get_task_report(task_id):
        with SessionLocal() as db:
            task = db.get(SessionTask, task_id)
            return json.loads(task.report_data) if task and task.report_data else None

    def session_tasks(session_id):
        with SessionLocal() as db:
            return [row.task_id for row in db.query(SessionTask).filter_by(session_id=session_id)]

    class Paper(Base):
        __tablename__ = "papers"

        id = Column(String(36), primary_key=True)  # UUID
        session_id = Column(String(8), nullable=False, index=True)
        filename = Column(String(255), nullable=False)
        file_path = Column(String(500), nullable=False)
        paper_id = Column(String(50), nullable=False)  # Extracted paper ID
        uploaded_at = Column(DateTime, default=datetime.utcnow)

    # Create engine and session factory
    engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=3600)
    SessionLocal = sessionmaker(bind=engine)

    def init_db():
        """Initialize the database tables. Silently skips if Postgres is unavailable."""
        try:
            Base.metadata.create_all(engine)
            print("Database tables created")
        except Exception as e:
            print(f"Postgres not available, using filesystem fallback: {e}")

    def check_connection():
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM sessions WHERE 1 = 0"))

    def get_db():
        """Get a database session."""
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def create_session(session_id: str = None, owner_digest: str = None) -> str:
        """Create a new session and return its ID."""
        if session_id is None:
            session_id = str(uuid.uuid4())[:8]
        db = SessionLocal()
        try:
            session = Session(id=session_id, status="active")
            db.add(session)
            if owner_digest:
                db.add(SessionOwner(session_id=session_id, digest=owner_digest))
            db.commit()
            return session_id
        finally:
            db.close()

    def get_session(session_id: str) -> Optional[dict]:
        """Get session data by ID."""
        db = SessionLocal()
        try:
            session = db.query(Session).filter(Session.id == session_id).first()
            if session:
                return {
                    "id": session.id,
                    "created_at": session.created_at.isoformat(),
                    "updated_at": session.updated_at.isoformat(),
                    "status": session.status,
                    "paper_count": session.paper_count,
                    "chunk_count": session.chunk_count,
                    "report_data": json.loads(session.report_data) if session.report_data else None,
                    "error_message": session.error_message,
                }
            return None
        finally:
            db.close()

    def update_session(session_id: str, **kwargs):
        """Update session fields."""
        db = SessionLocal()
        try:
            session = db.query(Session).filter(Session.id == session_id).first()
            if session:
                for key, value in kwargs.items():
                    if key == "report_data" and value is not None:
                        setattr(session, key, json.dumps(value))
                    else:
                        setattr(session, key, value)
                session.updated_at = datetime.utcnow()
                db.commit()
        finally:
            db.close()

    def update_session_paper_count(session_id: str, count: int):
        """Increment paper count for a session."""
        db = SessionLocal()
        try:
            session = db.query(Session).filter(Session.id == session_id).first()
            if session:
                session.paper_count = (session.paper_count or 0) + count
                session.updated_at = datetime.utcnow()
                db.commit()
        finally:
            db.close()

    def update_session_chunk_count(session_id: str, count: int):
        """Set chunk count for a session."""
        db = SessionLocal()
        try:
            session = db.query(Session).filter(Session.id == session_id).first()
            if session:
                session.chunk_count = count
                session.updated_at = datetime.utcnow()
                db.commit()
        finally:
            db.close()

    def delete_session(session_id: str):
        """Delete a session and its papers."""
        db = SessionLocal()
        try:
            db.query(SessionTask).filter_by(session_id=session_id).delete()
            db.query(SessionOwner).filter_by(session_id=session_id).delete()
            # Delete papers first
            db.query(Paper).filter(Paper.session_id == session_id).delete()
            # Delete session
            db.query(Session).filter(Session.id == session_id).delete()
            db.commit()
        finally:
            db.close()

    def add_paper(session_id: str, filename: str, file_path: str, paper_id: str):
        with SessionLocal.begin() as db:
            papers = db.query(Paper).filter_by(session_id=session_id)
            paper = papers.filter_by(file_path=file_path).first()
            if paper is None:
                db.add(Paper(id=str(uuid.uuid4()), session_id=session_id,
                             filename=filename, file_path=file_path, paper_id=paper_id))
                db.flush()
            db.get(Session, session_id).paper_count = papers.count()

    def get_session_papers(session_id: str) -> list:
        """Get all papers for a session."""
        db = SessionLocal()
        try:
            papers = db.query(Paper).filter(Paper.session_id == session_id).all()
            return [
                {
                    "id": p.id,
                    "filename": p.filename,
                    "file_path": p.file_path,
                    "paper_id": os.path.splitext(p.filename)[0],
                    "uploaded_at": p.uploaded_at.isoformat(),
                }
                for p in papers
            ]
        finally:
            db.close()

    def list_sessions(limit: int = 50, owner_digest: str = None) -> list:
        """List recent sessions."""
        db = SessionLocal()
        try:
            query = db.query(Session)
            if owner_digest is not None:
                query = query.join(SessionOwner, SessionOwner.session_id == Session.id).filter(SessionOwner.digest == owner_digest)
            sessions = query.order_by(Session.created_at.desc()).limit(limit).all()
            return [
                {
                    "id": s.id,
                    "created_at": s.created_at.isoformat(),
                    "status": s.status,
                    "paper_count": s.paper_count,
                    "chunk_count": s.chunk_count,
                }
                for s in sessions
            ]
        finally:
            db.close()

else:
    # Fallback stubs when SQLAlchemy is not available
    def init_db():
        print("SQLAlchemy not available - using filesystem fallback")

    def create_session(session_id: str = None, owner_digest: str = None) -> str:
        if session_id is None:
            session_id = str(uuid.uuid4())[:8]
        return session_id

    def get_session(session_id: str) -> Optional[dict]:
        return None

    def update_session(session_id: str, **kwargs):
        pass

    def update_session_paper_count(session_id: str, count: int):
        pass

    def update_session_chunk_count(session_id: str, count: int):
        pass

    def delete_session(session_id: str):
        pass

    def add_paper(session_id: str, filename: str, file_path: str, paper_id: str):
        pass

    def get_session_papers(session_id: str) -> list:
        return []

    def list_sessions(limit: int = 50, owner_digest: str = None) -> list:
        return []
