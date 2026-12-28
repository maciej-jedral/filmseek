import argparse

from filmseek.database import connect
from filmseek.migrate import migrate
from filmseek.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="filmseek")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="bring the database schema up to date")
    arguments = parser.parse_args()

    match arguments.command:
        case "migrate":
            run_migrate()
        case _:
            parser.error(f"unknown command: {arguments.command}")


def run_migrate() -> None:
    with connect(get_settings().database_url) as connection:
        applied = migrate(connection)
    for name in applied:
        print(f"Applied {name}")
    if not applied:
        print("Nothing to migrate")
