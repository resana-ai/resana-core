"""Keep long job descriptions from biasing trigram search plans."""

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ANALYZE discards values wider than 1 KiB from a text histogram. If the short
    # listings share a word, PostgreSQL can then estimate that nearly every long
    # description also matches. A fresh index removes the existing biased sample.
    # Suppress only this expression's histogram, preserving normal table statistics.
    op.execute(
        "CREATE INDEX ix_market_jobs_words_new ON platform.market_jobs"
        " USING gin (platform.fold(search_text) gin_trgm_ops)"
    )
    op.execute("ALTER INDEX platform.ix_market_jobs_words_new ALTER COLUMN 1 SET STATISTICS 0")
    op.execute("DROP INDEX platform.ix_market_jobs_words")
    op.execute("ALTER INDEX platform.ix_market_jobs_words_new RENAME TO ix_market_jobs_words")


def downgrade() -> None:
    op.execute("ALTER INDEX platform.ix_market_jobs_words ALTER COLUMN 1 SET STATISTICS -1")
    op.execute("ANALYZE platform.market_jobs")
