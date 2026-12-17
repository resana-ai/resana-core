"""One way to compare Persian and English text in a search, and an index for the job board."""

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

# Letters written in two ways become one; short vowels, joiners and every space go away, so that
# «می‌خواهم», «می خواهم» and «میخواهم» are the same. ``kit.text.fold`` does the same in Python.
TWO_WAYS = "يىےكةۀأإٱآؤئ۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩"
ONE_WAY = "یییکههااااوی01234567890123456789"
VOWELS = [*range(0x064B, 0x0660), 0x0670, *range(0x06D6, 0x06EE)]
GONE = [0x20, 0x09, 0x0A, 0x0D, 0xA0, 0x0640, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0xFEFF]


def upgrade() -> None:
    gone = "".join(f"\\{code:04X}" for code in [*GONE, *VOWELS])
    op.execute(f"""
        CREATE FUNCTION platform.fold(value text) RETURNS text
        LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
        AS $$ SELECT lower(translate(value, '{TWO_WAYS}' || U&'{gone}', '{ONE_WAY}')) $$
    """)
    # a trusted extension: the owner of the database may create it
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX ix_market_jobs_words ON platform.market_jobs"
        " USING gin (platform.fold(search_text) gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX platform.ix_market_jobs_words")
    op.execute("DROP FUNCTION platform.fold(text)")
