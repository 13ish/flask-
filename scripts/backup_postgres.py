import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


def main():
    database_url = os.environ.get("DATABASE_URL", "").strip()
    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname or not parsed.path:
        raise SystemExit("Set DATABASE_URL to a PostgreSQL connection URL.")

    backup_directory = Path(os.environ.get("BACKUP_DIRECTORY", "./backups")).expanduser()
    backup_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(backup_directory, 0o700)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backup_directory / f"race-atlas-{timestamp}.dump"

    database_environment = os.environ.copy()
    database_environment.update({
        "PGHOST": parsed.hostname,
        "PGPORT": str(parsed.port or 5432),
        "PGDATABASE": unquote(parsed.path.lstrip("/")),
        "PGUSER": unquote(parsed.username or ""),
        "PGPASSWORD": unquote(parsed.password or ""),
        "PGSSLMODE": parse_qs(parsed.query).get("sslmode", ["require"])[0],
    })
    try:
        subprocess.run(
            ["pg_dump", "--format=custom", "--file", str(backup_path)],
            env=database_environment,
            check=True,
        )
    except FileNotFoundError as error:
        raise SystemExit("pg_dump is required; install the PostgreSQL client tools.") from error
    except subprocess.CalledProcessError as error:
        backup_path.unlink(missing_ok=True)
        raise SystemExit(f"pg_dump failed with exit code {error.returncode}.") from error

    os.chmod(backup_path, 0o600)
    print(f"Created database backup: {backup_path}")
    print("Copy this file to encrypted off-site storage and test restoring it regularly.")


if __name__ == "__main__":
    main()
