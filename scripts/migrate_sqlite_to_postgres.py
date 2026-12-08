import argparse
import os
import sqlite3
import sys


def main():
    parser = argparse.ArgumentParser(description="Copy Race Atlas accounts and alert history into DATABASE_URL.")
    parser.add_argument("--confirm", action="store_true", help="confirm this one-time account-data migration")
    arguments = parser.parse_args()
    if not arguments.confirm:
        parser.error("pass --confirm after verifying the destination database")

    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url.startswith(("postgres://", "postgresql://")):
        parser.error("DATABASE_URL must point to the PostgreSQL destination")

    source_path = os.environ.get(
        "PELOTON_DATABASE_PATH",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "instance", "peloton.sqlite3"),
    )
    if not os.path.isfile(source_path):
        parser.error(f"SQLite source database does not exist: {source_path}")

    import app as race_atlas

    source = sqlite3.connect(source_path)
    source.row_factory = sqlite3.Row
    migrated_users = {}
    with source:
        users = source.execute(
            "SELECT id, email, password_hash, notification_email, notify_crashes, "
            "notify_attacks, notify_wins, created_at FROM users ORDER BY id"
        ).fetchall()
        alerts = source.execute(
            "SELECT user_id, event_id FROM delivered_alerts ORDER BY user_id, event_id"
        ).fetchall()

    with race_atlas.get_db() as destination:
        for user in users:
            existing = destination.execute(
                "SELECT id FROM users WHERE email = ?", (user["email"].lower(),)
            ).fetchone()
            if existing:
                destination_id = existing["id"]
            else:
                inserted = destination.execute(
                    """
                    INSERT INTO users (
                        email, password_hash, notification_email, notify_crashes,
                        notify_attacks, notify_wins, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id
                    """,
                    (
                        user["email"],
                        user["password_hash"],
                        user["notification_email"],
                        user["notify_crashes"],
                        user["notify_attacks"],
                        user["notify_wins"],
                        user["created_at"],
                    ),
                ).fetchone()
                destination_id = inserted["id"]
            migrated_users[user["id"]] = destination_id

        for alert in alerts:
            destination_id = migrated_users.get(alert["user_id"])
            if destination_id is not None:
                destination.execute(
                    "INSERT OR IGNORE INTO delivered_alerts (user_id, event_id) VALUES (?, ?)",
                    (destination_id, alert["event_id"]),
                )

        destination.execute(
            "SELECT setval(pg_get_serial_sequence('users', 'id'), "
            "COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM users"
        )

    source.close()
    print(f"Migrated or matched {len(users)} account(s) and {len(alerts)} alert-history row(s).")
    print("The SQLite source was left unchanged. Verify the destination before switching production traffic.")


if __name__ == "__main__":
    main()
