import os

import mysql.connector
from mysql.connector import Error
from mysql.connector.pooling import MySQLConnectionPool


DB_CONFIG = {
    "host": os.environ.get("MYSQL_HOST", "localhost"),
    "user": os.environ.get("MYSQL_USER", "root"),
    "password": os.environ.get("MYSQL_PASSWORD", ""),
    "database": os.environ.get("MYSQL_DATABASE", "focusflow"),
    "port": int(os.environ.get("MYSQL_PORT", "3306")),
}

connection_pool = MySQLConnectionPool(
    pool_name="focusflow_pool",
    pool_size=5,
    pool_reset_session=True,
    **DB_CONFIG,
)


def get_db_connection():
    return connection_pool.get_connection()


def column_exists(cursor, table_name, column_name):
    cursor.execute(f"SHOW COLUMNS FROM {table_name} LIKE %s", (column_name,))
    return cursor.fetchone() is not None


def ensure_users_table_schema(cursor):
    if not column_exists(cursor, "users", "name"):
        cursor.execute("ALTER TABLE users ADD COLUMN name VARCHAR(255) NULL AFTER id")

    cursor.execute("ALTER TABLE users MODIFY COLUMN id INT NOT NULL AUTO_INCREMENT")

    cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM users")
    next_id = cursor.fetchone()[0]
    cursor.execute(f"ALTER TABLE users AUTO_INCREMENT = {int(next_id)}")


def ensure_devices_table_schema(cursor):
    if not column_exists(cursor, "devices", "agent_key"):
        cursor.execute("ALTER TABLE devices ADD COLUMN agent_key VARCHAR(255) NULL AFTER invite_id")
    if not column_exists(cursor, "devices", "hostname"):
        cursor.execute("ALTER TABLE devices ADD COLUMN hostname VARCHAR(255) NULL AFTER agent_key")
    if not column_exists(cursor, "devices", "platform"):
        cursor.execute("ALTER TABLE devices ADD COLUMN platform VARCHAR(255) NULL AFTER hostname")
    if not column_exists(cursor, "devices", "agent_version"):
        cursor.execute("ALTER TABLE devices ADD COLUMN agent_version VARCHAR(255) NULL AFTER platform")
    if not column_exists(cursor, "devices", "last_seen_at"):
        cursor.execute("ALTER TABLE devices ADD COLUMN last_seen_at DATETIME NULL AFTER agent_detected_at")
    cursor.execute("ALTER TABLE devices MODIFY COLUMN id INT NOT NULL AUTO_INCREMENT")
    cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM devices")
    next_id = cursor.fetchone()[0]
    cursor.execute(f"ALTER TABLE devices AUTO_INCREMENT = {int(next_id)}")


def ensure_device_invites_table_schema(cursor):
    if not column_exists(cursor, "device_invites", "raw_token"):
        cursor.execute(
            "ALTER TABLE device_invites ADD COLUMN raw_token VARCHAR(255) NULL AFTER token_hash"
        )
    if not column_exists(cursor, "device_invites", "agent_registered_at"):
        cursor.execute(
            "ALTER TABLE device_invites ADD COLUMN agent_registered_at DATETIME NULL AFTER opened_at"
        )
    cursor.execute("ALTER TABLE device_invites MODIFY COLUMN id INT NOT NULL AUTO_INCREMENT")
    cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM device_invites")
    next_id = cursor.fetchone()[0]
    cursor.execute(f"ALTER TABLE device_invites AUTO_INCREMENT = {int(next_id)}")


def create_users_table():
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INT PRIMARY KEY AUTO_INCREMENT,
                name VARCHAR(255) NULL,
                email VARCHAR(255) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NULL,
                google_id VARCHAR(255) NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id INT PRIMARY KEY AUTO_INCREMENT,
                user_id INT NOT NULL,
                token_hash VARCHAR(255) NOT NULL,
                expires_at DATETIME NOT NULL,
                used_at DATETIME NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id INT PRIMARY KEY AUTO_INCREMENT,
                user_id INT NOT NULL,
                name VARCHAR(255) NOT NULL,
                status VARCHAR(50) NOT NULL DEFAULT 'active',
                invite_id INT NULL,
                agent_key VARCHAR(255) NULL,
                hostname VARCHAR(255) NULL,
                platform VARCHAR(255) NULL,
                agent_version VARCHAR(255) NULL,
                agent_detected_at DATETIME NULL,
                last_seen_at DATETIME NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS device_invites (
                id INT PRIMARY KEY AUTO_INCREMENT,
                user_id INT NOT NULL,
                device_name VARCHAR(255) NOT NULL,
                token_hash VARCHAR(255) NOT NULL UNIQUE,
                raw_token VARCHAR(255) NULL,
                expires_at DATETIME NOT NULL,
                opened_at DATETIME NULL,
                agent_registered_at DATETIME NULL,
                used_at DATETIME NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS focus_sessions (
                session_id INT PRIMARY KEY AUTO_INCREMENT,
                device_id INT NOT NULL,
                start_time DATETIME NOT NULL,
                end_time DATETIME NULL,
                status VARCHAR(50) NOT NULL DEFAULT 'running',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            )
            """
        )
        ensure_users_table_schema(cursor)
        ensure_devices_table_schema(cursor)
        ensure_device_invites_table_schema(cursor)
        connection.commit()
    except Error as exc:
        raise RuntimeError(f"Failed to initialize users table: {exc}")
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()
