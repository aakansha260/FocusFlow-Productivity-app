import argparse
import getpass
import os
import sys

from mysql.connector import Error

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(CURRENT_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


def _apply_db_env_from_args():
    parser = argparse.ArgumentParser(description="Migrate website_rules into site_catalog/site_rules.")
    parser.add_argument("--host", default=os.environ.get("MYSQL_HOST"))
    parser.add_argument("--user", default=os.environ.get("MYSQL_USER"))
    parser.add_argument("--password", default=os.environ.get("MYSQL_PASSWORD"))
    parser.add_argument("--database", default=os.environ.get("MYSQL_DATABASE"))
    parser.add_argument("--port", default=os.environ.get("MYSQL_PORT"))
    args = parser.parse_args()

    if args.host:
        os.environ["MYSQL_HOST"] = args.host
    if args.user:
        os.environ["MYSQL_USER"] = args.user
    if args.database:
        os.environ["MYSQL_DATABASE"] = args.database
    if args.port:
        os.environ["MYSQL_PORT"] = str(args.port)

    if args.password:
        os.environ["MYSQL_PASSWORD"] = args.password
    elif not os.environ.get("MYSQL_PASSWORD"):
        if sys.stdin.isatty():
            os.environ["MYSQL_PASSWORD"] = getpass.getpass("MySQL password: ")


_apply_db_env_from_args()

from database.db_connection import get_db_connection


def table_exists(cursor, table_name):
    cursor.execute("SHOW TABLES LIKE %s", (table_name,))
    return cursor.fetchone() is not None


def migrate_website_rules():
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()

        if not table_exists(cursor, "website_rules"):
            print("website_rules table not found. Nothing to migrate.")
            return 0

        if not table_exists(cursor, "site_catalog") or not table_exists(cursor, "site_rules"):
            print("site_catalog or site_rules tables not found. Aborting migration.")
            return 1

        cursor.execute(
            """
            SELECT domain,
                   MAX(CASE WHEN rule_type = 'block' THEN 1 ELSE 0 END) AS is_block
            FROM website_rules
            WHERE domain IS NOT NULL AND domain <> ''
            GROUP BY domain
            """
        )
        rows = cursor.fetchall() or []

        inserted_catalog = 0
        updated_rules = 0
        inserted_rules = 0

        for domain, is_block in rows:
            rule = "block" if int(is_block or 0) == 1 else "allow"
            cursor.execute(
                "INSERT INTO site_catalog (domain) VALUES (%s) ON DUPLICATE KEY UPDATE domain = VALUES(domain)",
                (domain,),
            )
            if cursor.rowcount > 0:
                inserted_catalog += 1

            cursor.execute("SELECT id FROM site_catalog WHERE domain = %s", (domain,))
            site_row = cursor.fetchone()
            if not site_row:
                continue
            site_id = site_row[0]

            cursor.execute("SELECT id FROM site_rules WHERE site_id = %s", (site_id,))
            if cursor.fetchone():
                cursor.execute(
                    "UPDATE site_rules SET rule = %s WHERE site_id = %s",
                    (rule, site_id),
                )
                updated_rules += 1
            else:
                cursor.execute(
                    "INSERT INTO site_rules (site_id, rule) VALUES (%s, %s)",
                    (site_id, rule),
                )
                inserted_rules += 1

        connection.commit()
        print(
            "Migration complete.",
            f"Catalog touched: {inserted_catalog}, Rules inserted: {inserted_rules}, Rules updated: {updated_rules}",
        )
        return 0
    except Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        print(f"Migration failed: {exc}")
        return 1
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


if __name__ == "__main__":
    raise SystemExit(migrate_website_rules())
