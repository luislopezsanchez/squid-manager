"""LDAP: verificar el certificado del servidor y CA propia (revisión externa 2026-12-25)

Revision ID: 0050
Revises: 0049
"""
from alembic import op
import sqlalchemy as sa

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ldap_config", sa.Column("verify_cert", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("ldap_config", sa.Column("ca_cert", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("ldap_config", "ca_cert")
    op.drop_column("ldap_config", "verify_cert")
