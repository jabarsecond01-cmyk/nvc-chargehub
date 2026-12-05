import os
import sys
import types
import unittest
from unittest.mock import Mock, patch

from db import DatabaseError, DatabaseIntegrityError, PostgresConnection, connect_database


class DatabaseConnectionTests(unittest.TestCase):
    def test_postgres_url_uses_dictionary_rows(self):
        raw_connection = Mock()
        database_url = "postgresql://user:password@host/database"
        driver_error = type("DriverError", (Exception,), {})
        integrity_error = type("IntegrityError", (driver_error,), {})
        row_factory = object()
        psycopg_module = types.ModuleType("psycopg")
        psycopg_module.__path__ = []
        psycopg_module.connect = Mock(return_value=raw_connection)
        psycopg_module.Error = driver_error
        psycopg_module.IntegrityError = integrity_error
        rows_module = types.ModuleType("psycopg.rows")
        rows_module.dict_row = row_factory
        with patch.dict(os.environ, {"DATABASE_URL": database_url}, clear=True):
            with patch.dict(
                sys.modules,
                {"psycopg": psycopg_module, "psycopg.rows": rows_module},
            ):
                connection = connect_database()
                self.assertIsInstance(connection, PostgresConnection)
                connection.cursor(dictionary=True)
                connection.start_transaction()

        psycopg_module.connect.assert_called_once_with(database_url)
        raw_connection.cursor.assert_called_once_with(row_factory=row_factory)

    def test_mysql_remains_the_default_without_database_url(self):
        mysql_connection = Mock()
        with patch.dict(os.environ, {}, clear=True):
            with patch("db.mysql.connector.connect", return_value=mysql_connection) as connect:
                connection = connect_database()

        self.assertIs(connection, mysql_connection)
        connect.assert_called_once_with(
            host="127.0.0.1",
            port=3306,
            user="root",
            password="",
            database="chargehub_nvc",
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
        )

    def test_postgres_cursor_errors_are_translated(self):
        driver_error = type("DriverError", (Exception,), {})
        integrity_error = type("IntegrityError", (driver_error,), {})
        raw_cursor = Mock()
        raw_connection = Mock()
        raw_connection.cursor.return_value = raw_cursor
        connection = PostgresConnection(
            raw_connection,
            object(),
            driver_error,
            integrity_error,
        )

        cursor = connection.cursor()
        raw_cursor.execute.side_effect = integrity_error("duplicate")
        with self.assertRaises(DatabaseIntegrityError):
            cursor.execute("INSERT INTO admins ...")

        raw_cursor.execute.side_effect = driver_error("connection lost")
        with self.assertRaises(DatabaseError):
            cursor.execute("SELECT 1")


if __name__ == "__main__":
    unittest.main()
