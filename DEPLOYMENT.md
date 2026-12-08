# Deploying Race Atlas

Race Atlas is a web app with a Flask backend, so the app must be hosted on a public HTTPS service for phones to use it without running a server on your computer. The included Render Blueprint configures a Gunicorn web service and a persistent disk for the SQLite database.

## Render setup

1. Push this repository to GitHub.
2. In Render, create a new Blueprint and connect the repository.
3. Review and apply `render.yaml`. It creates a paid web service and a paid managed PostgreSQL database with point-in-time recovery. Confirm current plan pricing in Render before applying.
4. Wait for the first deployment, then open the HTTPS URL Render assigns to the service.
5. Install the site from the browser on your phone. The app and its API will use the hosted URL; no local server is needed on the phone or computer.

The Blueprint generates a persistent `SECRET_KEY`, enables secure session cookies, and connects to managed PostgreSQL. The app fetches race and news data from its configured internet sources through the backend.

Set `SUPPORT_EMAIL` in the Render service environment before inviting users. The support page clearly reports when this contact is not configured.

`NEWS_FEEDS_ALLOWED` defaults to `0`, so Cyclingnews and Velo RSS headlines are not fetched or displayed until reuse permission has been confirmed. Only then change it to `1` in the web service environment and redeploy. This flag is an operator attestation, not a substitute for checking each publisher's terms.

## Background push

Generate a VAPID key pair on a trusted machine with `python scripts/generate_vapid_keys.py`. Add the resulting `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, and `VAPID_CLAIMS_EMAIL` to both the web service and `race-atlas-push-reminders` cron service in Render. Set the claims email to `mailto:<your-support-email>`. Never commit the private key or paste it into chat. The cron service checks every 15 minutes; Render cron has a minimum monthly charge plus runtime costs. Background push stays disabled until valid keys are set and a signed-in user subscribes a device.

## Database migration and backups

The app still uses SQLite for local development. Before switching a deployment with existing accounts, take a backup and run `scripts/migrate_sqlite_to_postgres.py --confirm` once from a trusted machine with both `DATABASE_URL` and `PELOTON_DATABASE_PATH` set. The migration keeps the SQLite source unchanged, copies account password hashes and alert history, and maps existing email accounts without overwriting destination accounts. Verify the destination before directing users to it.

Paid Render Postgres includes point-in-time recovery; verify the recovery window for your workspace in the Render dashboard. For an independent backup, install PostgreSQL client tools and run `python scripts/backup_postgres.py` with `DATABASE_URL` set. The script creates a restricted local dump; copy it to encrypted off-site storage and test restoring it. A dump left on the app host is not an off-site backup.

## Updates and app stores

Deployments from the connected Git branch publish new versions. The service worker checks for an update when the app opens and when it returns to the foreground, then reloads an already-installed app when the new version is ready.

Race schedules and public headlines can be browsed as a guest. Accounts are only needed for email alerts, account settings, and device push subscriptions. Browser reminders use race dates (the source does not provide start times) and are checked while the app is open. The scheduled push worker checks date-based events every 15 minutes. The app includes public Privacy and Support pages and password-confirmed account deletion.

Before public release, confirm the news publishers permit displaying their headlines and links, and set a real `SUPPORT_EMAIL`. App Store submission also requires replacing the sample privacy/support wording with contact and policy details appropriate to the operator and jurisdiction.

This makes the hosted site installable as a PWA. Publishing in the Apple App Store or Google Play is a separate step that requires native packaging and each store's review; it does not remove the need for this hosted backend. The hosted Blueprint uses managed PostgreSQL; keep backups enabled and test restore procedures before launch.

The local `instance/` database is intentionally excluded from Git and will not be copied by deployment. New hosted accounts start in the hosted database.