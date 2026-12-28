import argparse
import sys

from filmseek.corpus import CORPUS_SHA256, CORPUS_URL
from filmseek.database import connect
from filmseek.download import DownloadError, download
from filmseek.load import MINIMUM_WORDS, load
from filmseek.migrate import migrate
from filmseek.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="filmseek")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="bring the database schema up to date")
    commands.add_parser("load", help="download the films and load them into the database")
    arguments = parser.parse_args()

    match arguments.command:
        case "migrate":
            run_migrate()
        case "load":
            run_load()
        case _:
            parser.error(f"unknown command: {arguments.command}")


def run_migrate() -> None:
    with connect(get_settings().database_url) as connection:
        applied = migrate(connection)
    for name in applied:
        print(f"Applied {name}")
    if not applied:
        print("Nothing to migrate")


def run_load() -> None:
    settings = get_settings()
    archive = settings.data_directory / "MovieSummaries.tar.gz"
    print(f"Fetching {CORPUS_URL}, unless it is already in {settings.data_directory}/")
    try:
        download(CORPUS_URL, CORPUS_SHA256, archive)
    except DownloadError as error:
        # Prints the message to stderr and exits with status 1.
        sys.exit(str(error))

    with connect(settings.database_url) as connection:
        result = load(connection, archive)
    print(f"Loaded {result.loaded:,} films")
    print(f"Skipped {result.without_metadata:,} plots without metadata")
    print(f"Skipped {result.without_plot:,} films without a plot")
    print(f"Skipped {result.too_short:,} films with a plot under {MINIMUM_WORDS} words")
