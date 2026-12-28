"""Run the guarded Render database preflight using a private Windows clipboard read."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit


def read_render_url():
    powershell = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
    output = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); [Console]::Write((Get-Clipboard -Raw))"],
        check=True, capture_output=True, timeout=15,
    )
    url = output.stdout.decode("utf-8-sig").strip()
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme not in {"postgresql", "postgres"} or not parts.password or not parts.username
            or not host.startswith("dpg-") or not host.endswith(".ohio-postgres.render.com")
            or parts.path != "/fieldplanner" or parts.fragment or "\n" in url or "\r" in url):
        raise ValueError("The clipboard does not contain the Render Ohio External Database URL.")
    return url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--turnover", action="store_true", help="Select only New Site Turnover Survey storage.")
    scope.add_argument("--personal-visits", action="store_true", help="Select only personal Site Visits storage.")
    scope.add_argument("--gps", action="store_true", help="Select only GPS storage. Default scope is sessions and attachments.")
    parser.add_argument("--apply", action="store_true", help="Apply the selected migrations after a verified Render backup.")
    args = parser.parse_args()
    try:
        url = read_render_url()
        if urlsplit(url).username in {"fieldplanner_user", "fieldplanner_user_v2"}:
            raise ValueError("Use the new credential that has never been shared in chat.")
        from sqlalchemy.engine import make_url

        parsed = make_url(url)
        ssl_mode = parsed.query.get("sslmode", "require")
        if ssl_mode not in {"verify-full", "verify-ca", "require"}:
            raise ValueError("Only a TLS connection is accepted.")
        parsed = parsed.update_query_dict({"sslmode": ssl_mode, "connect_timeout": "10"})
        environment = {**os.environ, "DATABASE_URL": parsed.render_as_string(hide_password=False),
                       "FIELD_PLANNER_DATABASE_INSTANCE_ID": "field-planner-production"}
        command = [sys.executable, str(Path(__file__).with_name("database.py"))]
        if args.gps:
            command.append("--gps")
        if args.turnover:
            command.append("--turnover")
        if args.personal_visits:
            command.append("--personal-visits")
        if args.apply:
            command.append("--apply")
        return subprocess.run(command, env=environment, check=False).returncode
    except ValueError:
        print("Copy the fresh TLS-enabled Render External Database URL and try again.", file=sys.stderr)
    except Exception as error:
        print(f"The private clipboard operation failed ({type(error).__name__}).", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
