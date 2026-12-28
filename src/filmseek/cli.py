import argparse
import sys
import time

from filmseek.corpus import CORPUS_SHA256, CORPUS_URL
from filmseek.database import connect
from filmseek.download import DownloadError, download
from filmseek.embed import count_missing_embeddings, embed_films
from filmseek.embedder import get_embedder
from filmseek.load import MINIMUM_WORDS, load
from filmseek.migrate import migrate
from filmseek.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="filmseek")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="bring the database schema up to date")
    commands.add_parser("load", help="download the films and load them into the database")
    commands.add_parser("embed", help="make embeddings for the films that have none")
    arguments = parser.parse_args()

    match arguments.command:
        case "migrate":
            run_migrate()
        case "load":
            run_load()
        case "embed":
            run_embed()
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


def run_embed() -> None:
    embedder = get_embedder()
    with connect(get_settings().database_url) as connection:
        total = count_missing_embeddings(connection, embedder.model)
        print(f"{total:,} films to embed with {embedder.model}")
        done = 0
        start = time.monotonic()
        for batch in embed_films(connection, embedder):
            done += batch
            per_second = done / (time.monotonic() - start)
            minutes_left = (total - done) / per_second / 60
            print(
                f"{done:,} of {total:,}, {per_second:.0f} per second, {minutes_left:.0f} min left"
            )
