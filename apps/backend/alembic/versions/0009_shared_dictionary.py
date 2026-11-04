"""Retain definitions independently of source texts, including legacy conflicts."""

import unicodedata

from alembic import op
import sqlalchemy as sa

revision = "0009_shared_dictionary"
down_revision = "0008_complete_vocabulary"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    if "dictionary_entries" not in sa.inspect(connection).get_table_names():
        op.create_table("dictionary_entries",
            sa.Column("owner_id", sa.String(), primary_key=True),
            sa.Column("language", sa.String(), primary_key=True),
            sa.Column("word", sa.String(), primary_key=True),
            sa.Column("definition", sa.String(), nullable=False),
            sa.Column("alternate_definitions", sa.JSON(), nullable=False),
        )
    entries = sa.Table("dictionary_entries", sa.MetaData(), autoload_with=connection)
    saved = {(row["owner_id"], row["language"], row["word"]): dict(row)
             for row in connection.execute(sa.select(entries)).mappings()}
    rows = list(connection.execute(sa.text(
        "SELECT w.id, w.owner_id, t.language, w.word, w.translation "
        "FROM word_frequencies w JOIN texts t ON w.text_id=t.id AND w.owner_id=t.owner_id "
        "WHERE w.translation IS NOT NULL ORDER BY w.id"
    )).mappings())
    # Prefer NFC spellings, then the oldest row. Never merge case or ss/ß.
    rows.sort(key=lambda row: (row["word"] != unicodedata.normalize("NFC", row["word"]), row["id"]))
    for row in rows:
        if not row["translation"].strip():
            continue
        key = (row["owner_id"], row["language"].strip().lower(), unicodedata.normalize("NFC", row["word"]))
        definition = row["translation"]
        if key not in saved:
            saved[key] = dict(owner_id=key[0], language=key[1], word=key[2],
                              definition=definition, alternate_definitions=[])
            connection.execute(entries.insert().values(**saved[key]))
        elif definition != saved[key]["definition"] and definition not in saved[key]["alternate_definitions"]:
            saved[key]["alternate_definitions"] = [*saved[key]["alternate_definitions"], definition]
            connection.execute(entries.update().where(
                entries.c.owner_id == key[0], entries.c.language == key[1], entries.c.word == key[2],
            ).values(alternate_definitions=saved[key]["alternate_definitions"]))


def downgrade() -> None:
    # Additive compatibility rollback: keep definitions, including those whose
    # sources were deleted. Older application versions ignore this table.
    pass
