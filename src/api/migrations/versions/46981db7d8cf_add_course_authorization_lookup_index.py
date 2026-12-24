"""Add a non-unique index for course collaboration checks.

Revision ID: 46981db7d8cf
Revises: cd0e94cc68b1
Create Date: 2026-12-24 04:32:20.672261
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "46981db7d8cf"
down_revision = "cd0e94cc68b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Index active grants without blocking concurrent writes during the build."""
    if op.get_bind().dialect.name == "mysql":
        op.execute(
            "ALTER TABLE ai_course_auth "
            "ADD INDEX ix_ai_course_auth_user_course_status (user_id, course_id, status), "
            "ALGORITHM=INPLACE, LOCK=NONE"
        )
        return
    with op.batch_alter_table("ai_course_auth", schema=None) as batch_op:
        batch_op.create_index(
            "ix_ai_course_auth_user_course_status",
            ["user_id", "course_id", "status"],
            unique=False,
        )


def downgrade() -> None:
    """Remove only the collaboration lookup index."""
    if op.get_bind().dialect.name == "mysql":
        op.execute(
            "ALTER TABLE ai_course_auth DROP INDEX ix_ai_course_auth_user_course_status, "
            "ALGORITHM=INPLACE, LOCK=NONE"
        )
        return
    with op.batch_alter_table("ai_course_auth", schema=None) as batch_op:
        batch_op.drop_index("ix_ai_course_auth_user_course_status")
