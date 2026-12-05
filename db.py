import os

import mysql.connector


class DatabaseError(Exception):
    pass


class DatabaseIntegrityError(DatabaseError):
    pass


DATABASE_ERROR_TYPES = (mysql.connector.Error, DatabaseError)
DATABASE_INTEGRITY_ERROR_TYPES = (
    mysql.connector.IntegrityError,
    DatabaseIntegrityError,
)


class PostgresCursor:
    def __init__(self, cursor, error_type, integrity_error_type):
        self._cursor = cursor
        self._error_type = error_type
        self._integrity_error_type = integrity_error_type

    def _call(self, method, *args, **kwargs):
        try:
            return method(*args, **kwargs)
        except self._integrity_error_type as error:
            raise DatabaseIntegrityError(str(error)) from error
        except self._error_type as error:
            raise DatabaseError(str(error)) from error

    def execute(self, *args, **kwargs):
        return self._call(self._cursor.execute, *args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self._call(self._cursor.executemany, *args, **kwargs)

    def fetchone(self):
        return self._call(self._cursor.fetchone)

    def fetchall(self):
        return self._call(self._cursor.fetchall)

    @property
    def rowcount(self):
        return self._call(lambda: self._cursor.rowcount)

    def close(self):
        return self._call(self._cursor.close)


class PostgresConnection:
    def __init__(self, connection, dict_row_factory, error_type, integrity_error_type):
        self._connection = connection
        self._dict_row_factory = dict_row_factory
        self._error_type = error_type
        self._integrity_error_type = integrity_error_type

    def cursor(self, dictionary=False):
        row_factory = self._dict_row_factory if dictionary else None
        try:
            cursor = self._connection.cursor(row_factory=row_factory)
        except self._integrity_error_type as error:
            raise DatabaseIntegrityError(str(error)) from error
        except self._error_type as error:
            raise DatabaseError(str(error)) from error
        return PostgresCursor(cursor, self._error_type, self._integrity_error_type)

    def start_transaction(self):
        # Psycopg starts a transaction automatically on the first statement.
        return None

    def commit(self):
        self._call(self._connection.commit)

    def rollback(self):
        self._call(self._connection.rollback)

    def close(self):
        self._call(self._connection.close)

    def _call(self, method):
        try:
            return method()
        except self._integrity_error_type as error:
            raise DatabaseIntegrityError(str(error)) from error
        except self._error_type as error:
            raise DatabaseError(str(error)) from error


def using_postgres():
    return bool(os.getenv("DATABASE_URL"))


def connect_database():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        import psycopg
        from psycopg.rows import dict_row

        try:
            connection = psycopg.connect(database_url)
        except psycopg.IntegrityError as error:
            raise DatabaseIntegrityError(str(error)) from error
        except psycopg.Error as error:
            raise DatabaseError(str(error)) from error
        return PostgresConnection(
            connection,
            dict_row,
            psycopg.Error,
            psycopg.IntegrityError,
        )

    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "chargehub_nvc"),
        charset="utf8mb4",
        collation="utf8mb4_unicode_ci",
    )
