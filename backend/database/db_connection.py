import os
from pathlib import Path

import mysql.connector
from mysql.connector import Error
from mysql.connector.pooling import MySQLConnectionPool


DB_CONFIG = {
    "host": os.environ.get("MYSQL_HOST", "localhost"),
    "user": os.environ.get("MYSQL_USER", "root"),
    "password": os.environ.get("MYSQL_PASSWORD", "aaka26"),
    "database": os.environ.get("MYSQL_DATABASE", "focusflow"),
    "port": int(os.environ.get("MYSQL_PORT", "3306")),
}

connection_pool = MySQLConnectionPool(
    pool_name="focusflow_pool",
    pool_size=5,
    pool_reset_session=True,
    **DB_CONFIG,
)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def get_db_connection():
    return connection_pool.get_connection()


def table_exists(cursor, table_name):
    cursor.execute(
        """
        SELECT 1
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = DATABASE()
        AND TABLE_NAME = %s
        """,
        (table_name,),
    )
    return cursor.fetchone() is not None


def init_schema_if_missing():
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        if table_exists(cursor, "users"):
            return

        if not SCHEMA_PATH.exists():
            raise RuntimeError(f"Schema file not found at {SCHEMA_PATH}")

        print("Initializing database schema...")
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        for _ in cursor.execute(schema_sql, multi=True):
            pass
        connection.commit()
        print("Database schema initialized.")
    except Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        raise RuntimeError(f"Failed to initialize schema: {exc}")
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()

