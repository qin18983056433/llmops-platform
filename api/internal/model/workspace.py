from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, String, Text, DateTime, Uuid, UniqueConstraint, CheckConstraint
from internal.extension.database_extension import db


class WorkspaceMember(db.Model):
    __tablename__ = "workspace_member"
    __table_args__ = (UniqueConstraint("owner_id", "account_id", name="uq_workspace_member"),
                      CheckConstraint("role in ('admin','editor','viewer')", name="ck_workspace_member_role"))
    id = Column(Uuid, primary_key=True, default=uuid4)
    owner_id = Column(Uuid, nullable=False, index=True)
    account_id = Column(Uuid, nullable=False, index=True)
    role = Column(String(16), nullable=False, default="viewer")
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class ModelProviderConfig(db.Model):
    __tablename__ = "model_provider_config"
    __table_args__ = (UniqueConstraint("owner_id", "provider", name="uq_workspace_provider"),)
    id = Column(Uuid, primary_key=True, default=uuid4)
    owner_id = Column(Uuid, nullable=False, index=True)
    provider = Column(String(40), nullable=False)
    sealed = Column(Text, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)


class WorkspaceConversation(db.Model):
    __tablename__ = "workspace_conversation"
    __table_args__ = (UniqueConstraint("owner_id", "account_id", name="uq_workspace_conversation"),)
    id = Column(Uuid, primary_key=True, default=uuid4)
    owner_id = Column(Uuid, nullable=False, index=True)
    account_id = Column(Uuid, nullable=False)
    conversation_id = Column(Uuid, nullable=False)
