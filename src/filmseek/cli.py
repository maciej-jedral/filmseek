import argparse
import sys
import time
from datetime import UTC, datetime

from filmseek.corpus import CORPUS_SHA256, CORPUS_URL
from filmseek.database import connect
from filmseek.download import DownloadError, download
from filmseek.embed import count_missing_embeddings, embed_films
from filmseek.embedder import get_embedder
from filmseek.evaluate import (
    JUDGEMENTS_FILE,
    QUERIES_FILE,
    VARIANTS,
    Outcome,
    QueriesError,
    answer_keys,
    by_category,
    check_films_exist,
    evaluate,
    find_unjudged,
    read_judgements,
    read_queries,
    summarise,
)
from filmseek.films import count_films, find_film
from filmseek.load import MINIMUM_WORDS, load
from filmseek.migrate import migrate
from filmseek.results import RESULTS_DIRECTORY, ResultsError, results_file, save_results
from filmseek.search import EmbeddingsMissingError
from filmseek.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="filmseek")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="bring the database schema up to date")
    commands.add_parser("load", help="download the films and load them into the database")
    commands.add_parser("embed", help="make embeddings for the films that have none")
    evaluate_parser = commands.add_parser(
        "evaluate", help="measure every kind of search with the test queries"
    )
    evaluate_parser.add_argument(
        "--save", metavar="NAME", help=f"also write the results to {RESULTS_DIRECTORY}/NAME.json"
    )
    evaluate_parser.add_argument(
        "--replace", action="store_true", help="let --save overwrite a file that exists"
    )
    commands.add_parser(
        "unjudged", help="print the films that searches found and nobody has judged"
    )
    arguments = parser.parse_args()
    if arguments.command == "evaluate" and arguments.replace and arguments.save is None:
        evaluate_parser.error("--replace needs --save")

    match arguments.command:
        case "migrate":
            run_migrate()
        case "load":
            run_load()
        case "embed":
            run_embed()
        case "evaluate":
            run_evaluate(arguments.save, arguments.replace)
        case "unjudged":
            run_unjudged()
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


def run_evaluate(save_as: str | None, replace: bool) -> None:
    # Checked first, because the searches take a while.
    try:
        file = None if save_as is None else results_file(RESULTS_DIRECTORY, save_as, replace)
    except ResultsError as error:
        sys.exit(str(error))

    embedder = get_embedder()
    with connect(get_settings().database_url) as connection:
        try:
            queries = read_queries(QUERIES_FILE)
            keys = answer_keys(queries, read_judgements(JUDGEMENTS_FILE))
            check_films_exist(connection, keys)
            outcomes: dict[str, list[Outcome]] = {}
            for name, search in VARIANTS.items():
                outcomes[name] = evaluate(connection, embedder, queries, keys, search)
                print_evaluation(name, outcomes[name])
        except (QueriesError, EmbeddingsMissingError) as error:
            sys.exit(str(error))
        films = count_films(connection)

    if file is not None:
        save_results(file, datetime.now(UTC), films, embedder.model, outcomes)
        print(f"\nSaved the results to {file}")


def print_evaluation(name: str, outcomes: list[Outcome]) -> None:
    print(f"\n{name} search, {len(outcomes)} queries; times are medians in milliseconds")
    print(f"{'':10}{'original list':>18}{'completed list':>18}")
    print(
        f"{'':10}{'recall@10':>10}{'MRR@10':>8}{'recall@10':>10}{'MRR@10':>8}{'precision@10':>14}"
        f"{'total':>7}{'embed':>7}{'database':>10}"
    )
    for label, group in by_category(outcomes).items():
        summary = summarise(group)
        print(
            f"{label:10}{summary.original.recall:10.2f}{summary.original.reciprocal_rank:8.2f}"
            f"{summary.completed.recall:10.2f}{summary.completed.reciprocal_rank:8.2f}"
            f"{summary.precision:14.2f}"
            f"{summary.total_ms:7.0f}{summary.embedding_ms:7.0f}{summary.database_ms:10.0f}"
        )

    print(f"Films in the top 10 that nobody has judged: {sum(len(o.unjudged) for o in outcomes)}")
    print("Missed:")
    for outcome in outcomes:
        if outcome.missed:
            titles = ", ".join(film.title for film in outcome.missed)
            print(f"  [{outcome.category}] {outcome.query}: {titles}")


def run_unjudged() -> None:
    embedder = get_embedder()
    with connect(get_settings().database_url) as connection:
        try:
            queries = read_queries(QUERIES_FILE)
            keys = answer_keys(queries, read_judgements(JUDGEMENTS_FILE))
            unjudged = find_unjudged(connection, embedder, queries, keys)
        except (QueriesError, EmbeddingsMissingError) as error:
            sys.exit(str(error))
        for query, film_ids in unjudged.items():
            print(f"\n## {query}")
            for film_id in film_ids:
                film = find_film(connection, film_id)
                assert film is not None
                print(f"{film.id} {film.title} ({film.year}): {film.plot}")
