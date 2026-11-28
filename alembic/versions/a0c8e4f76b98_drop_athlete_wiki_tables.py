"""drop the athlete wiki tables

Revision ID: a0c8e4f76b98
Revises: f9b7d3e65a87
Create Date: 2026-10-31

The athlete wiki is retired (D2) and its stack went with #592; the rendered pages were exported as
well (``C:/Users/lukad/traen-exports/2026-10-28/wiki/``), because claims rendered into page
bodies on read.

    wiki_pages 56 · wiki_links 150 · wiki_revisions 376

Dropped from the verified export, on the owner's sign-off (worklog D4, D11): every row is in
``C:/Users/lukad/traen-exports/2026-10-28/tables/`` (``MANIFEST.md``: per-file row counts and
sha256, and the freeze baseline of each table's write counters). No foreign key crosses from these
tables into another group of the drop list, so this group can be declined alone.

The downgrade recreates the tables EMPTY, as they stood at ``fbecbbc02c79`` (structure, not values:
the ``c3f9a1d7e2b4`` / ``f7c2a9e4b1d3`` precedent) with their indexes, constraints and row-level
security. The migration tests downgrade below this revision, and older downgrades drop these
tables' indexes by name. The rows come back only from the export.

Stacked on the current head (never an edit of an existing migration: every migration on ``main``
has already run against production).
"""

from __future__ import annotations

from alembic import op

revision: str = "a0c8e4f76b98"
down_revision: str | None = "f9b7d3e65a87"
branch_labels: str | None = None
depends_on: str | None = None

#: Children before the tables they reference.
_TABLES = (
    "wiki_links",
    "wiki_revisions",
    "wiki_pages",
)

_RECREATE_SQL = r"""
CREATE TABLE wiki_pages (
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    slug text NOT NULL,
    kind text NOT NULL,
    iso_week text,
    title text,
    canonical_title text,
    frontmatter json NOT NULL,
    body_md text NOT NULL,
    revision integer NOT NULL,
    updated_at text,
    CONSTRAINT wiki_pages_pkey PRIMARY KEY (athlete_id, slug),
    CONSTRAINT wiki_pages_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
ALTER TABLE ONLY wiki_pages FORCE ROW LEVEL SECURITY;
ALTER TABLE wiki_pages ENABLE ROW LEVEL SECURITY;
CREATE POLICY wiki_pages_tenant_isolation ON wiki_pages USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE TABLE wiki_links (
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    from_slug text NOT NULL,
    to_slug text NOT NULL,
    CONSTRAINT wiki_links_pkey PRIMARY KEY (athlete_id, from_slug, to_slug),
    CONSTRAINT wiki_links_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
ALTER TABLE ONLY wiki_links FORCE ROW LEVEL SECURITY;
ALTER TABLE wiki_links ENABLE ROW LEVEL SECURITY;
CREATE POLICY wiki_links_tenant_isolation ON wiki_links USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));

CREATE SEQUENCE wiki_revisions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
CREATE TABLE wiki_revisions (
    id integer NOT NULL,
    slug text NOT NULL,
    revision integer NOT NULL,
    frontmatter json,
    body_md text,
    author text NOT NULL,
    reason text,
    ts text NOT NULL,
    athlete_id uuid DEFAULT (current_setting('app.athlete_id'::text))::uuid NOT NULL,
    CONSTRAINT wiki_revisions_pkey PRIMARY KEY (id),
    CONSTRAINT wiki_revisions_athlete_id_fkey FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
);
ALTER SEQUENCE wiki_revisions_id_seq OWNED BY wiki_revisions.id;
ALTER TABLE ONLY wiki_revisions ALTER COLUMN id SET DEFAULT nextval('wiki_revisions_id_seq'::regclass);
CREATE INDEX ix_wiki_revisions_athlete_id ON wiki_revisions USING btree (athlete_id);
CREATE INDEX ix_wiki_revisions_slug ON wiki_revisions USING btree (athlete_id, slug);
CREATE UNIQUE INDEX ux_wiki_revisions_slug_revision ON wiki_revisions USING btree (athlete_id, slug, revision);
ALTER TABLE ONLY wiki_revisions FORCE ROW LEVEL SECURITY;
ALTER TABLE wiki_revisions ENABLE ROW LEVEL SECURITY;
CREATE POLICY wiki_revisions_tenant_isolation ON wiki_revisions USING ((athlete_id = (current_setting('app.athlete_id'::text))::uuid)) WITH CHECK ((athlete_id = (current_setting('app.athlete_id'::text))::uuid));
"""


def upgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)


def downgrade() -> None:
    op.execute(_RECREATE_SQL)
