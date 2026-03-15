import datetime
import os
import random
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


def get_columns(cursor, table_name):
    cursor.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
        """,
        (table_name,),
    )
    return {row[0] for row in cursor.fetchall()}


def pick_column(columns, candidates):
    lowered = {name.lower(): name for name in columns}
    for candidate in candidates:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]
    return None


def classify_productivity(value):
    if value is None:
        return None
    if isinstance(value, (int, bool)):
        return bool(value)
    lowered = str(value).strip().lower()
    if lowered in {"1", "true", "yes", "productive", "work", "focus", "education", "learning"}:
        return True
    if lowered in {
        "0",
        "false",
        "no",
        "unproductive",
        "distracting",
        "distraction",
        "social",
        "entertainment",
        "gaming",
        "games",
    }:
        return False
    return None


def duration_minutes_value(duration_column, minutes):
    lowered = duration_column.lower()
    if "ms" in lowered:
        return int(minutes * 60000)
    if "sec" in lowered:
        return int(minutes * 60)
    return int(minutes)


def build_insert(cursor, table_name, payload):
    columns = get_columns(cursor, table_name)
    filtered = {key: value for key, value in payload.items() if key in columns}
    if not filtered:
        return None, None
    col_names = ", ".join(filtered.keys())
    placeholders = ", ".join(["%s"] * len(filtered))
    values = list(filtered.values())
    return f"INSERT INTO {table_name} ({col_names}) VALUES ({placeholders})", values


def seed_focus_sessions(cursor, device_id):
    if not table_exists(cursor, "focus_sessions"):
        return 0

    columns = get_columns(cursor, "focus_sessions")
    duration_col = pick_column(
        columns,
        [
            "duration_minutes",
            "duration_min",
            "duration_seconds",
            "duration_secs",
            "duration_ms",
            "duration_milliseconds",
            "duration",
            "total_minutes",
            "total_seconds",
            "focused_minutes",
            "focused_seconds",
        ],
    )
    start_col = pick_column(columns, ["start_time", "started_at", "start_at", "session_start", "start_ts"])
    end_col = pick_column(columns, ["end_time", "ended_at", "end_at", "session_end", "end_ts"])
    created_col = pick_column(columns, ["created_at", "logged_at", "timestamp"])

    if "device_id" not in columns:
        return 0

    now = datetime.datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    total_inserted = 0

    for day_offset in range(7):
        day = now - datetime.timedelta(days=day_offset)
        sessions_for_day = 2 if day_offset < 3 else 1
        for session_index in range(sessions_for_day):
            start_time = day.replace(hour=9 + session_index * 3)
            duration = random.choice([25, 35, 45, 60, 75])
            end_time = start_time + datetime.timedelta(minutes=duration)

            payload = {"device_id": device_id}
            if duration_col:
                payload[duration_col] = duration_minutes_value(duration_col, duration)
            if start_col:
                payload[start_col] = start_time
            if end_col:
                payload[end_col] = end_time
            if created_col:
                payload[created_col] = start_time

            query, values = build_insert(cursor, "focus_sessions", payload)
            if query:
                cursor.execute(query, values)
                total_inserted += 1

    return total_inserted


def select_catalog_items(cursor, table_name):
    if not table_exists(cursor, table_name):
        return []

    columns = get_columns(cursor, table_name)
    id_col = pick_column(columns, ["id", "app_id", "site_id", "website_id", "catalog_id"])
    identifier_col = pick_column(columns, ["app_identifier", "domain", "url", "host", "name", "title"])
    display_col = pick_column(columns, ["display_name", "app_name", "site", "name", "title"])
    class_col = pick_column(columns, ["is_productive", "productive", "productivity", "classification", "category"])
    if not identifier_col and not display_col:
        return []

    select_columns = []
    if id_col:
        select_columns.append(id_col)
    if identifier_col:
        select_columns.append(identifier_col)
    if display_col and display_col not in select_columns:
        select_columns.append(display_col)
    if class_col:
        select_columns.append(class_col)
    cursor.execute(f"SELECT {', '.join(select_columns)} FROM {table_name} LIMIT 50")
    rows = cursor.fetchall()

    items = []
    for row in rows:
        index = 0
        row_id = None
        if id_col:
            row_id = row[index]
            index += 1
        row_identifier = row[index] if identifier_col else None
        index += 1 if identifier_col else 0
        row_display = row[index] if display_col else None
        index += 1 if display_col else 0
        row_class = row[index] if class_col else None

        name_value = row_display or row_identifier or "Unknown"
        items.append(
            {
                "id": row_id,
                "identifier": row_identifier,
                "name": name_value,
                "class": row_class,
                "class_col": class_col,
            }
        )
    return items


def seed_usage(cursor, device_id, usage_table, catalog_table, usage_name_candidates, usage_id_candidates):
    if not table_exists(cursor, usage_table):
        return 0

    usage_columns = get_columns(cursor, usage_table)
    if "device_id" not in usage_columns:
        return 0

    duration_col = pick_column(
        usage_columns,
        [
            "duration_minutes",
            "duration_min",
            "duration_seconds",
            "duration_secs",
            "duration_ms",
            "duration_milliseconds",
            "duration",
            "total_minutes",
            "total_seconds",
        ],
    )
    time_col = pick_column(usage_columns, ["start_time", "started_at", "logged_at", "created_at", "timestamp"])
    usage_name_col = pick_column(usage_columns, usage_name_candidates)
    usage_id_col = pick_column(usage_columns, usage_id_candidates)

    catalog_items = select_catalog_items(cursor, catalog_table)
    productive = [item for item in catalog_items if classify_productivity(item["class"]) is True]
    distractions = [item for item in catalog_items if classify_productivity(item["class"]) is False]

    selections = []
    if distractions:
        selections.extend(distractions[:3])
    if productive:
        selections.extend(productive[:3])
    if not selections:
        selections = catalog_items[:5]

    if not selections:
        return 0

    now = datetime.datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    total_inserted = 0

    for index, item in enumerate(selections):
        duration = random.choice([10, 15, 20, 30, 45])
        start_time = now - datetime.timedelta(minutes=duration * (index + 1))

        payload = {"device_id": device_id}
        if duration_col:
            payload[duration_col] = duration_minutes_value(duration_col, duration)
        if time_col:
            payload[time_col] = start_time
        if usage_id_col and item["id"] is not None:
            payload[usage_id_col] = item["id"]
        elif usage_name_col:
            payload[usage_name_col] = item["identifier"] or item["name"]
        else:
            continue

        query, values = build_insert(cursor, usage_table, payload)
        if query:
            cursor.execute(query, values)
            total_inserted += 1

    return total_inserted


def main():
    connection = get_connection()
    cursor = connection.cursor()
    try:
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
            print("No active device found. Connect a device first.")
            return

        device_id = row[0]
        focus_count = seed_focus_sessions(cursor, device_id)
        app_count = seed_usage(
            cursor,
            device_id,
            "app_usage",
            "app_catalog",
            ["app_identifier", "app_name", "name", "application", "title"],
            ["app_id", "application_id", "catalog_id"],
        )
        site_count = seed_usage(
            cursor,
            device_id,
            "site_usage",
            "site_catalog",
            ["site", "domain", "url", "host", "name"],
            ["site_id", "website_id", "catalog_id"],
        )
        connection.commit()
        print(
            f"Seeded dashboard data for device {device_id}: "
            f"{focus_count} focus sessions, {app_count} app usage rows, {site_count} site usage rows."
        )
    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    main()
