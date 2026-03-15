import os
from pathlib import Path

import mysql.connector


BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"


def load_env_file():
    if not ENV_FILE.exists():
        return

    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue

        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        os.environ.setdefault(key, value)


load_env_file()


DB_CONFIG = {
    "host": os.environ.get("MYSQL_HOST", "localhost"),
    "user": os.environ.get("MYSQL_USER", "root"),
    "password": os.environ.get("MYSQL_PASSWORD", ""),
    "database": os.environ.get("MYSQL_DATABASE", "focusflow"),
    "port": int(os.environ.get("MYSQL_PORT", "3306")),
}


def get_connection():
    return mysql.connector.connect(**DB_CONFIG)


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


def column_exists(cursor, table_name, column_name):
    cursor.execute(
        """
        SELECT 1
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
        """,
        (table_name, column_name),
    )
    return cursor.fetchone() is not None


def shift_time_columns(cursor, table_name, days):
    time_columns = [col for col in ["start_time", "end_time", "created_at", "logged_at", "timestamp"] if column_exists(cursor, table_name, col)]
    if not time_columns:
        return 0

    updates = ", ".join([f"{col} = {col} - INTERVAL %s DAY" for col in time_columns])
    cursor.execute(
        f"""
        UPDATE {table_name}
        SET {updates}
        WHERE {time_columns[0]} >= UTC_DATE() - INTERVAL 7 DAY
        """,
        tuple([days] * len(time_columns)),
    )
    return cursor.rowcount


def main():
    connection = get_connection()
    cursor = connection.cursor()
    try:
        if not table_exists(cursor, "devices"):
            print("Devices table not found.")
            return

        cursor.execute(
            """
            SELECT id
            FROM devices
            WHERE status = 'active'
            ORDER BY created_at DESC
            LIMIT 1
            """
        )
        row = cursor.fetchone()
        if not row:
            print("No active device found.")
            return

        days_shift = 30
        focus_updated = 0
        app_updated = 0
        site_updated = 0

        if table_exists(cursor, "focus_sessions"):
            focus_updated = shift_time_columns(cursor, "focus_sessions", days_shift)
        if table_exists(cursor, "app_usage"):
            app_updated = shift_time_columns(cursor, "app_usage", days_shift)
        if table_exists(cursor, "site_usage"):
            site_updated = shift_time_columns(cursor, "site_usage", days_shift)

        connection.commit()
        print(
            f"Shifted recent usage rows back by {days_shift} days. "
            f"focus_sessions={focus_updated}, app_usage={app_updated}, site_usage={site_updated}."
        )
    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    main()
