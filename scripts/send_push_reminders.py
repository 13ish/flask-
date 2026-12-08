import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import app as race_atlas


def same_day_events(races, pinned_ids, today):
    events = []
    pinned = set(pinned_ids)
    for race in races:
        if race.get("date") != today:
            continue
        if race.get("status") == "upcoming":
            events.append({
                "id": f"race:{race['id']}:{today}",
                "title": f"Race day: {race['name']}",
                "body": f"{race['name']} is scheduled for today.",
                "priority": 1,
            })
        elif race.get("status") == "finished":
            for rider in race.get("riders", []):
                if rider.get("id") in pinned and (
                    rider.get("winner") is True or rider.get("position") == 1
                ):
                    events.append({
                        "id": f"win:{race['id']}:{rider['id']}:{today}",
                        "title": "Pinned rider win",
                        "body": f"{rider['name']} won {race['name']}.",
                        "priority": 0,
                    })
    return sorted(events, key=lambda event: event["priority"])[:5]


def main():
    configuration = race_atlas.get_vapid_configuration()
    if configuration is None:
        print("Push reminders skipped: configure VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, and VAPID_CLAIMS_EMAIL.")
        return

    try:
        from pywebpush import WebPushException, webpush
    except ImportError as error:
        raise SystemExit("Install requirements.txt before running the push worker.") from error

    with race_atlas.get_db() as connection:
        subscriptions = connection.execute(
            "SELECT id, subscription_json, pinned_rider_ids_json, timezone_name FROM push_subscriptions"
        ).fetchall()
    if not subscriptions:
        print("Push reminders skipped: no devices are subscribed.")
        return

    data, _, _ = race_atlas.get_full_feed()
    sent_count = 0
    expired_count = 0
    for subscription in subscriptions:
        try:
            local_today = datetime.now(ZoneInfo(subscription["timezone_name"])).date().isoformat()
        except (ZoneInfoNotFoundError, ValueError):
            local_today = datetime.now(timezone.utc).date().isoformat()
        try:
            pinned_ids = json.loads(subscription["pinned_rider_ids_json"])
        except (TypeError, json.JSONDecodeError):
            pinned_ids = []
        events = same_day_events(data.get("races", []), pinned_ids, local_today)

        for event in events:
            with race_atlas.get_db() as connection:
                already_sent = connection.execute(
                    "SELECT 1 FROM push_deliveries WHERE subscription_id = ? AND event_id = ?",
                    (subscription["id"], event["id"]),
                ).fetchone()
            if already_sent:
                continue
            payload = json.dumps({
                "title": event["title"],
                "body": event["body"],
                "url": "/",
            })
            try:
                webpush(
                    subscription_info=json.loads(subscription["subscription_json"]),
                    data=payload,
                    vapid_private_key=configuration["private_key"].replace("\\n", "\n"),
                    vapid_claims={"sub": configuration["claims_email"]},
                    ttl=3600,
                )
            except WebPushException as error:
                response = getattr(error, "response", None)
                status = getattr(response, "status_code", None)
                if status in {404, 410}:
                    with race_atlas.get_db() as connection:
                        connection.execute(
                            "DELETE FROM push_subscriptions WHERE id = ?",
                            (subscription["id"],),
                        )
                    expired_count += 1
                    break
                race_atlas.app.logger.warning(
                    "Push delivery failed for subscription %s (status %s).",
                    subscription["id"],
                    status,
                )
                continue

            with race_atlas.get_db() as connection:
                connection.execute(
                    "INSERT OR IGNORE INTO push_deliveries (subscription_id, event_id) VALUES (?, ?)",
                    (subscription["id"], event["id"]),
                )
            sent_count += 1

    print(f"Push reminders sent: {sent_count}; expired subscriptions removed: {expired_count}.")


if __name__ == "__main__":
    main()
