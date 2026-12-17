"""Protect existing personal Career Copilot runs, confirmations and receipts."""

from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE platform.agent_runs
        SET private = true
        WHERE agent = 'resana.talent_copilot' AND executor = 'core'
          AND on_behalf_of IS NOT NULL AND NOT private
    """)
    # Only Core's personal decisions. Never reassign a team or product approval.
    op.execute("""
        UPDATE platform.approvals AS a
        SET subject_only = true
        FROM platform.agent_runs AS r
        WHERE a.run_id = r.id AND a.org_id = r.org_id
          AND a.on_behalf_of = r.on_behalf_of AND a.agent = r.agent
          AND r.agent = 'resana.talent_copilot' AND r.executor = 'core'
          AND a.product = 'core' AND a.kind IN ('agent_question','tool_call')
          AND a.approver_role IS NULL AND a.approver_ids = '[]'::jsonb
          AND NOT a.subject_only
    """)
    op.execute("""
        UPDATE platform.agent_ledger AS l
        SET entry = l.entry || '{"subject_only": true}'::jsonb
        FROM platform.agent_runs AS r
        WHERE l.run_id = r.id AND l.org_id = r.org_id
          AND l.on_behalf_of = r.on_behalf_of AND l.agent = r.agent
          AND r.agent = 'resana.talent_copilot' AND r.executor = 'core'
          AND (l.entry->>'subject_only') IS DISTINCT FROM 'true'
    """)


def downgrade() -> None:
    # Disclosure is irreversible. Retain the narrower visibility even on rollback.
    pass
