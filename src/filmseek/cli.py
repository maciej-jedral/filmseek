import argparse
import sys
import time

from filmseek.corpus import CORPUS_SHA256, CORPUS_URL
from filmseek.database import connect
from filmseek.download import DownloadError, download
from filmseek.embed import count_missing_embeddings, embed_films
from filmseek.embedder import get_embedder
from filmseek.evaluate import (
    QUERIES_FILE,
    VARIANTS,
    Outcome,
    QueriesError,
    check_films_exist,
    evaluate,
    read_queries,
    summarise,
)
from filmseek.load import MINIMUM_WORDS, load
from filmseek.migrate import migrate
from filmseek.search import EmbeddingsMissingError
from filmseek.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="filmseek")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="bring the database schema up to date")
    commands.add_parser("load", help="download the films and load them into the database")
    commands.add_parser("embed", help="make embeddings for the films that have none")
    commands.add_parser("evaluate", help="measure every kind of search with the test queries")
    arguments = parser.parse_args()

    match arguments.command:
        case "migrate":
            run_migrate()
        case "load":
            run_load()
        case "embed":
            run_embed()
        case "evaluate":
            run_evaluate()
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


def run_evaluate() -> None:
    queries = read_queries(QUERIES_FILE)
    embedder = get_embedder()
    with connect(get_settings().database_url) as connection:
        try:
            check_films_exist(connection, queries)
            for name, search in VARIANTS.items():
                print_evaluation(name, evaluate(connection, embedder, queries, search))
        except (QueriesError, EmbeddingsMissingError) as error:
            sys.exit(str(error))


def print_evaluation(name: str, outcomes: list[Outcome]) -> None:
    # dict.fromkeys removes duplicates and, unlike a set, keeps the order.
    categories = dict.fromkeys(outcome.category for outcome in outcomes)
    rows = {"overall": outcomes} | {
        category: [outcome for outcome in outcomes if outcome.category == category]
        for category in categories
    }

    print(f"\n{name} search, {len(outcomes)} queries; times are medians in milliseconds")
    print(f"{'':10}{'recall@10':>10}{'MRR@10':>8}{'total':>7}{'embed':>7}{'database':>10}")
    for label, group in rows.items():
        summary = summarise(group)
        print(
            f"{label:10}{summary.recall:10.2f}{summary.mrr:8.2f}{summary.total_ms:7.0f}"
            f"{summary.embedding_ms:7.0f}{summary.database_ms:10.0f}"
        )

    print("Missed:")
    for outcome in outcomes:
        if outcome.missed:
            print(f"  [{outcome.category}] {outcome.query}: {', '.join(outcome.missed)}")
