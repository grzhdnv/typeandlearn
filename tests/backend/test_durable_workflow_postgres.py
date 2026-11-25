"""Run production workflow acceptance on PostgreSQL when a disposable URL is supplied."""
import os
from urllib.parse import quote
from uuid import uuid4
import unittest

from sqlalchemy import create_engine, text
import test_durable_workflow as workflow_tests
import test_structured_highlights as highlight_tests


@unittest.skipUnless(os.environ.get("TYPEANDLEARN_TEST_POSTGRES_URL"), "Disposable PostgreSQL URL not supplied")
class DurableWorkflowPostgresTests(workflow_tests.DurableWorkflowTests):
    def setUp(self):
        url = os.environ["TYPEANDLEARN_TEST_POSTGRES_URL"]
        schema = "workflow_" + uuid4().hex
        admin = create_engine(url)
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        def cleanup():
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            admin.dispose()
        self.addCleanup(cleanup)
        self.database_url_override = url + ("&" if "?" in url else "?") + "options=" + quote("-csearch_path=" + schema, safe="")
        super().setUp()


@unittest.skipUnless(os.environ.get("TYPEANDLEARN_TEST_POSTGRES_URL"), "Disposable PostgreSQL URL not supplied")
class WorkMigrationPostgresTests(unittest.TestCase):
    def setUp(self):
        from alembic.config import Config
        from unittest import mock
        from core import database
        url = os.environ["TYPEANDLEARN_TEST_POSTGRES_URL"]
        schema = "migration_" + uuid4().hex
        admin = create_engine(url)
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        self.engine = create_engine(url + ("&" if "?" in url else "?") + "options=" + quote("-csearch_path=" + schema, safe=""))
        def cleanup():
            self.engine.dispose()
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            admin.dispose()
        self.addCleanup(cleanup)
        self.enterContext(mock.patch.object(database, "engine", self.engine))
        self.config = Config("alembic.ini")
        self.config.set_main_option("script_location", "apps/backend/alembic")

    def test_populated_upgrade_and_rollback(self):
        from typing import cast
        import test_provider_migration as migrations
        migrations.ProviderMigrationTests.test_durable_work_upgrade_preserves_rows_and_resume_identity_on_rollback(
            cast(migrations.ProviderMigrationTests, self))


@unittest.skipUnless(os.environ.get("TYPEANDLEARN_TEST_POSTGRES_URL"), "Disposable PostgreSQL URL not supplied")
class HighlightStoragePostgresTests(highlight_tests.SavedHighlightTests):
    def setUp(self):
        url = os.environ["TYPEANDLEARN_TEST_POSTGRES_URL"]
        schema = "highlights_" + uuid4().hex
        admin = create_engine(url)
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        def cleanup():
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            admin.dispose()
        self.addCleanup(cleanup)
        self.database_url_override = url + ("&" if "?" in url else "?") + "options=" + quote("-csearch_path=" + schema, safe="")
        super().setUp()
