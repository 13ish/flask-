import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as race_atlas
from scripts.send_push_reminders import same_day_events
from scripts.generate_vapid_keys import generate_keys


class RaceAtlasTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_database_path = race_atlas.DATABASE_PATH
        race_atlas.DATABASE_PATH = str(Path(self.temp_dir.name) / "test.sqlite3")
        race_atlas.init_db()
        race_atlas.app.config.update(TESTING=True)
        self.client = race_atlas.app.test_client()

    def tearDown(self):
        race_atlas.DATABASE_PATH = self.original_database_path
        self.temp_dir.cleanup()

    def create_account(self):
        csrf_token = self.client.get("/api/auth/status").get_json()["csrf_token"]
        response = self.client.post(
            "/api/auth/register",
            json={"email": "tester@example.com", "password": "long-test-password"},
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(response.status_code, 201)
        return response.get_json()["csrf_token"]

    def test_guest_can_load_public_race_and_news_data(self):
        data = race_atlas.validate_full_feed({"races": [], "source_name": "Test calendar"})
        with (
            patch.object(race_atlas, "get_full_feed", return_value=(data, "test", True)),
            patch.object(race_atlas, "get_cycling_intelligence", return_value={"articles": [], "sources": []}),
        ):
            self.assertEqual(self.client.get("/api/races").status_code, 200)
            self.assertEqual(self.client.get("/api/intelligence").status_code, 200)

    def test_news_feeds_stay_disabled_until_operator_confirms_reuse(self):
        with patch.dict(os.environ, {"NEWS_FEEDS_ALLOWED": "0"}), patch.object(
            race_atlas, "parse_intelligence_feed", side_effect=AssertionError("feed must not be fetched")
        ):
            result = race_atlas.get_cycling_intelligence(force_refresh=True)
        self.assertEqual(result["articles"], [])
        self.assertTrue(all(not source["ok"] for source in result["sources"]))

    def test_blank_source_name_uses_missing_value(self):
        data = race_atlas.validate_full_feed({"races": [], "source_name": "  "})
        self.assertIsNone(data["source_name"])

    def test_invalid_source_name_is_rejected(self):
        for source_name in ([], "x" * 121):
            with self.subTest(source_name=type(source_name).__name__):
                with self.assertRaises(ValueError):
                    race_atlas.validate_full_feed({"races": [], "source_name": source_name})

    def test_postgres_adapter_translates_sqlite_insert_and_parameters(self):
        class FakeConnection:
            def execute(self, statement, parameters):
                self.statement = statement
                self.parameters = parameters
                return "cursor"

        raw_connection = FakeConnection()
        connection = race_atlas.DatabaseConnection(raw_connection, use_postgres=True)
        self.assertEqual(
            connection.execute(
                "INSERT OR IGNORE INTO delivered_alerts (user_id, event_id) VALUES (?, ?)",
                (7, "race-win"),
            ),
            "cursor",
        )
        self.assertEqual(
            raw_connection.statement,
            "INSERT INTO delivered_alerts (user_id, event_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        )
        self.assertEqual(raw_connection.parameters, (7, "race-win"))

    def test_uci_source_label_stays_within_feed_limit(self):
        with (
            patch.object(race_atlas, "get_uci_calendar_races", return_value=([], [])),
            patch.object(race_atlas, "get_uci_rider_roster", return_value=[{"id": "r", "name": "Rider", "team": "Team"}]),
            patch.object(race_atlas, "get_uci_team_standings", return_value=([], "2026-01-01")),
        ):
            race_atlas._uci_feed_cache.update({"loaded_at": 0.0, "data": None})
            data = race_atlas.get_uci_full_feed()
        self.assertLessEqual(len(data["source_info"]["name"]), 120)

    def test_support_email_is_validated_before_rendering(self):
        with patch.dict(os.environ, {"SUPPORT_EMAIL": "help@example.com"}):
            self.assertIn(b"mailto:help@example.com", self.client.get("/support").data)
        with patch.dict(os.environ, {"SUPPORT_EMAIL": "javascript:alert(1)"}):
            self.assertNotIn(b"mailto:", self.client.get("/support").data)

    def test_account_deletion_requires_password_and_cascades_alerts(self):
        csrf_token = self.create_account()
        user_id = self.client.get("/api/auth/status").get_json()["user"]["id"]
        with race_atlas.get_db() as connection:
            connection.execute(
                "INSERT INTO delivered_alerts (user_id, event_id) VALUES (?, ?)",
                (user_id, "test-event"),
            )
            push_subscription_id = connection.execute(
                """
                INSERT INTO push_subscriptions (
                    user_id, endpoint, subscription_json, pinned_rider_ids_json, timezone_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?) RETURNING id
                """,
                (user_id, "https://push.example/subscription", "{}", "[]", "UTC", "2026-01-01T00:00:00+00:00"),
            ).fetchone()["id"]
            connection.execute(
                "INSERT INTO push_deliveries (subscription_id, event_id) VALUES (?, ?)",
                (push_subscription_id, "test-push-event"),
            )

        rejected = self.client.delete(
            "/api/account",
            json={"password": "wrong-password", "confirmation": "DELETE"},
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(rejected.status_code, 401)

        deleted = self.client.delete(
            "/api/account",
            json={"password": "long-test-password", "confirmation": "DELETE"},
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertIsNone(self.client.get("/api/auth/status").get_json()["user"])
        with race_atlas.get_db() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM users").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM delivered_alerts").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM push_subscriptions").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM push_deliveries").fetchone()[0], 0)

    def test_push_subscriptions_require_account_and_valid_configuration(self):
        self.assertFalse(self.client.get("/api/push/config").get_json()["enabled"])
        self.assertEqual(self.client.post("/api/push/subscriptions", json={}).status_code, 401)
        csrf_token = self.create_account()
        subscription = {
            "endpoint": "https://push.example/subscription",
            "keys": {"p256dh": "public-key", "auth": "auth-secret"},
        }
        payload = {
            "subscription": subscription,
            "pinned_rider_ids": ["rider-1"],
            "timezone": "America/Los_Angeles",
        }
        environment = {
            "VAPID_PUBLIC_KEY": "public-key",
            "VAPID_PRIVATE_KEY": "private-key",
            "VAPID_CLAIMS_EMAIL": "mailto:help@example.com",
        }
        with patch.dict(os.environ, environment):
            self.assertTrue(self.client.get("/api/push/config").get_json()["enabled"])
            invalid_timezone = {**payload, "timezone": "Not/A_Timezone"}
            rejected = self.client.post(
                "/api/push/subscriptions", json=invalid_timezone,
                headers={"X-CSRF-Token": csrf_token},
            )
            self.assertEqual(rejected.status_code, 400)
            saved = self.client.post(
                "/api/push/subscriptions", json=payload,
                headers={"X-CSRF-Token": csrf_token},
            )
            self.assertEqual(saved.status_code, 200)
            with race_atlas.get_db() as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM push_subscriptions").fetchone()[0], 1)
            removed = self.client.delete(
                "/api/push/subscriptions", json={"endpoint": subscription["endpoint"]},
                headers={"X-CSRF-Token": csrf_token},
            )
            self.assertEqual(removed.status_code, 200)
            with race_atlas.get_db() as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM push_subscriptions").fetchone()[0], 0)

    def test_vapid_helper_creates_a_p256_key_pair(self):
        private_key, public_key = generate_keys()
        self.assertIn("BEGIN PRIVATE KEY", private_key)
        self.assertGreaterEqual(len(public_key), 80)

    def test_push_worker_selects_only_today_and_pinned_wins(self):
        events = same_day_events([
            {"id": "today", "name": "Today Race", "date": "2026-12-06", "status": "upcoming", "riders": []},
            {"id": "win", "name": "Finished Race", "date": "2026-12-06", "status": "finished", "riders": [{"id": "rider-1", "name": "Rider One", "position": 1}]},
            {"id": "past", "name": "Past Race", "date": "2026-12-05", "status": "upcoming", "riders": []},
        ], ["rider-1"], "2026-12-06")
        self.assertEqual([event["id"] for event in events], ["win:win:rider-1:2026-12-06", "race:today:2026-12-06"])

    def test_public_policy_and_support_pages_render(self):
        self.assertEqual(self.client.get("/privacy").status_code, 200)
        self.assertEqual(self.client.get("/support").status_code, 200)


if __name__ == "__main__":
    unittest.main()
