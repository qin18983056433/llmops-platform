"""Workspace membership and encrypted model provider settings."""
from alembic import op
import sqlalchemy as sa

revision = "c7f14a8d93e2"
down_revision = "b017b44df199"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("workspace_member",
                    sa.Column("id", sa.Uuid(), nullable=False),
                    sa.Column("owner_id", sa.Uuid(), nullable=False),
                    sa.Column("account_id", sa.Uuid(), nullable=False),
                    sa.Column("role", sa.String(16), nullable=False),
                    sa.Column("created_at", sa.DateTime(), nullable=False),
                    sa.PrimaryKeyConstraint("id"),
                    sa.UniqueConstraint("owner_id", "account_id", name="uq_workspace_member"),
                    sa.CheckConstraint("role in ('admin','editor','viewer')", name="ck_workspace_member_role"))
    op.create_index("ix_workspace_member_owner_id", "workspace_member", ["owner_id"])
    op.create_index("ix_workspace_member_account_id", "workspace_member", ["account_id"])
    op.create_table("model_provider_config",
                    sa.Column("id", sa.Uuid(), nullable=False),
                    sa.Column("owner_id", sa.Uuid(), nullable=False),
                    sa.Column("provider", sa.String(40), nullable=False),
                    sa.Column("sealed", sa.Text(), nullable=False),
                    sa.Column("updated_at", sa.DateTime(), nullable=False),
                    sa.PrimaryKeyConstraint("id"),
                    sa.UniqueConstraint("owner_id", "provider", name="uq_workspace_provider"))
    op.create_index("ix_model_provider_config_owner_id", "model_provider_config", ["owner_id"])
    op.create_table("workspace_conversation",
                    sa.Column("id", sa.Uuid(), nullable=False), sa.Column("owner_id", sa.Uuid(), nullable=False),
                    sa.Column("account_id", sa.Uuid(), nullable=False), sa.Column("conversation_id", sa.Uuid(), nullable=False),
                    sa.PrimaryKeyConstraint("id"),
                    sa.UniqueConstraint("owner_id", "account_id", name="uq_workspace_conversation"))
    op.create_index("ix_workspace_conversation_owner_id", "workspace_conversation", ["owner_id"])


def downgrade():
    op.drop_table("workspace_conversation")
    op.drop_table("model_provider_config")
    op.drop_table("workspace_member")
