"""Entidades mínimas de conversación, atención humana y cola de WhatsApp."""

from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from app.db.database import Base, utcnow


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("channel", "client_id", name="uq_conversation_channel_client"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    client_id = Column(String(128), nullable=False)
    channel = Column(String(20), nullable=False)
    state = Column(String(20), nullable=False, default="bot")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    messages = relationship("Message", back_populates="conversation")
    support_cases = relationship("SupportCase", back_populates="conversation")


class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String(36), ForeignKey("conversations.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    sources = Column(Text, nullable=False, default="[]")
    external_id = Column(String(200), nullable=True, unique=True)
    response_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    conversation = relationship("Conversation", back_populates="messages")


class SupportCase(Base):
    __tablename__ = "support_cases"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String(36), ForeignKey("conversations.id"), nullable=False, index=True)
    state = Column(String(20), nullable=False, default="open", index=True)
    reason = Column(Text, nullable=False, default="")
    summary = Column(Text, nullable=False, default="")
    assigned_to = Column(String(128), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    conversation = relationship("Conversation", back_populates="support_cases")


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (
        Index("ix_webhook_event_ready", "status", "available_at"),
    )

    id = Column(String(160), primary_key=True)
    kind = Column(String(20), nullable=False, default="inbound")
    phone_number_id = Column(String(64), nullable=False, default="")
    client_id = Column(String(128), nullable=False)
    text = Column(Text, nullable=False, default="")
    payload_type = Column(String(30), nullable=False, default="text")
    conversation_id = Column(String(36), ForeignKey("conversations.id"), nullable=True, index=True)
    status = Column(String(20), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    available_at = Column(DateTime, nullable=False, default=utcnow)
    locked_at = Column(DateTime, nullable=True)
    reply_text = Column(Text, nullable=True)
    result_json = Column(Text, nullable=True)
    outbound_id = Column(String(160), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class ClientProfile(Base):
    """Registro local por conversacion; no modifica las tablas existentes."""
    __tablename__ = "client_profiles"
    conversation_id = Column(String(36), ForeignKey("conversations.id"), primary_key=True)
    name = Column(String(160), nullable=False, default="")
    company = Column(String(160), nullable=False, default="")
    serial = Column(String(160), nullable=False, default="")
    initial_query = Column(Text, nullable=False, default="")
    registration_end_id = Column(Integer, nullable=True)


class TechnicalIntake(Base):
    """Datos tecnicos del formulario; tabla nueva, sin alterar columnas previas."""
    __tablename__ = "technical_intakes"
    conversation_id = Column(String(36), ForeignKey("conversations.id"), primary_key=True)
    payload = Column(Text, nullable=False, default="{}")


class ChatContext(Base):
    """Session boundary, without deleting the permanent conversation history."""
    __tablename__ = "chat_contexts"
    conversation_id = Column(String(36), ForeignKey("conversations.id"), primary_key=True)
    start_after_id = Column(Integer, nullable=False, default=0)
    last_inbound_at = Column(DateTime, nullable=True)
