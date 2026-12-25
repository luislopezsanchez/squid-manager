"""Admins: cierre de sesión en el servidor (auditoría 2026-12-24, ACC-3)

Revision ID: 0049
Revises: 0048
"""
from alembic import op
import sqlalchemy as sa

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("admins", sa.Column("sesiones_cerradas_en", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("admins", "sesiones_cerradas_en")
