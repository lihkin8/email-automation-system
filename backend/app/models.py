# app/models.py
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Index, Text, Boolean
from sqlalchemy.orm import relationship, declarative_base
import enum
from sqlalchemy.dialects.postgresql import ENUM, JSONB

from app.timeutils import utcnow

Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True, autoincrement=True)
    google_id = Column(String(255), unique=True, nullable=False)
    email = Column(String(255), unique=True, nullable=False)
    name = Column(String(255), nullable=False)
    avatar_url = Column(String(512))
    gmail_refresh_token = Column(Text)  # Fernet-encrypted at rest
    resume_url = Column(String(512))  # The storage key.
    resume_filename = Column(String(255))  # As uploaded.
    follow_up_days = Column(Integer, default=3)
    created_at = Column(DateTime(timezone=True), default=utcnow)

class EmailType(str, enum.Enum):
    MAIN = "MAIN"
    FOLLOW_UP = "FOLLOW_UP"

class TemplateType(str, enum.Enum):
    MAIN = "MAIN"
    FOLLOW_UP = "FOLLOW_UP"

class EmailStatus(str, enum.Enum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"

class CampaignStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"

class ContactSource(str, enum.Enum):
    TEXT_FILE = "TEXT_FILE"
    APOLLO = "APOLLO"

class ContactList(Base):
    __tablename__ = 'contact_lists'
    __table_args__ = (
        Index('idx_contact_lists_user', 'user_id'),
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    name = Column(String(255), nullable=False)
    source = Column(String(50), nullable=False)  # a ContactSource value
    created_at = Column(DateTime(timezone=True), default=utcnow)

    recruiters = relationship("Recruiter", back_populates="contact_list")


class Recruiter(Base):
    __tablename__ = 'recruiters'
    __table_args__ = (
        Index('idx_recruiters_user_list', 'user_id', 'contact_list_id'),
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    # Nullable in the database: rows from before 0002 have no owner.
    user_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    contact_list_id = Column(Integer, ForeignKey('contact_lists.id'), nullable=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False)
    company = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    contact_list = relationship("ContactList", back_populates="recruiters")
    emails = relationship("Email", back_populates="recruiter")

class Email(Base):
    __tablename__ = 'emails'
    __table_args__ = (
        Index('idx_emails_campaign_status', 'campaign_id', 'email_type', 'status'),
        Index('idx_emails_user_created', 'user_id', 'created_at'),
        Index('idx_emails_recruiter', 'recruiter_id'),
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    # Nullable in the database: rows from before 0002 have no owner.
    user_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    campaign_id = Column(Integer, ForeignKey('campaigns.id', ondelete='CASCADE'), nullable=True)
    recruiter_id = Column(Integer, ForeignKey('recruiters.id'), nullable=False)
    email_type = Column(ENUM('MAIN', 'FOLLOW_UP', name='emailtype', create_type=False), nullable=False)
    subject = Column(String(255), nullable=False)
    status = Column(ENUM('PENDING', 'SENT', 'FAILED', name='emailstatus', create_type=False), nullable=False)
    tracking_id = Column(String(255), unique=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    is_opened = Column(Boolean, default=False)

    # Add these relationship definitions back
    recruiter = relationship("Recruiter", back_populates="emails")
    tracking_events = relationship("EmailTracking", back_populates="email")


class Template(Base):
    __tablename__ = 'templates'
    __table_args__ = (
        Index('idx_templates_user', 'user_id'),
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    name = Column(String(255), nullable=False)
    type = Column(ENUM('MAIN', 'FOLLOW_UP', name='templatetype', create_type=False), nullable=False)
    subject = Column(String(255), nullable=False)
    body_html = Column(Text, nullable=False)
    variables = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        Index("idx_campaigns_user", "user_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String(255), nullable=False)
    template_id = Column(Integer, ForeignKey("templates.id"), nullable=False)
    contact_list_id = Column(Integer, ForeignKey("contact_lists.id"), nullable=False)
    follow_up_template_id = Column(Integer, ForeignKey("templates.id"), nullable=True)
    follow_up_days = Column(Integer, nullable=False, default=5, server_default="5")
    status = Column(
        ENUM("DRAFT", "RUNNING", "PAUSED", "COMPLETED", name="campaignstatus", create_type=False),
        nullable=False,
        default=CampaignStatus.DRAFT,
        server_default="DRAFT",
    )
    created_at = Column(DateTime(timezone=True), default=utcnow)


class EmailTracking(Base):
    __tablename__ = 'email_tracking'
    __table_args__ = (
        Index('idx_email_tracking_email', 'email_id'),
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    # Nullable in the database: rows from before 0002 have no owner.
    user_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    email_id = Column(Integer, ForeignKey('emails.id', ondelete='CASCADE'), nullable=False)
    opened_at = Column(DateTime(timezone=True), default=utcnow)
    user_agent = Column(String(512))
    ip_address = Column(String(45))

    email = relationship("Email", back_populates="tracking_events")
