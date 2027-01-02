import argparse
import random
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from filmseek.database.connection import connect
from filmseek.database.migrate import migrate
from filmseek.evaluation.evaluate import (
    EXPECTED_FILMS_QUERIES_FILE,
    Outcome,
    QueriesError,
    agreement,
    by_category,
    check_films_exist,
    evaluate_all,
    read_queries,
    summarise,
)
from filmseek.evaluation.judge_found_films import (
    FOUND_FILMS_QUERIES_FILE,
    JUDGE_ANSWERS_FILE,
    Verdict,
    clear_winner,
    compare_searches,
    count_agreements,
    decide,
    of_pair,
    read_comparison_queries,
    read_judgements,
    still_to_judge,
    tally,
)
from filmseek.evaluation.judging import JudgingError, prepare, record
from filmseek.evaluation.rerank import (
    CANDIDATES,
    Recording,
    RerankError,
)
from filmseek.evaluation.rerank import prepare as prepare_rerank
from filmseek.evaluation.rerank import record as record_rerank
from filmseek.evaluation.results import (
    EXPECTED_FILMS_RESULTS,
    FOUND_FILMS_RESULTS,
    MODELS_FILE,
    save_comparisons,
    save_models,
    save_results,
)
from filmseek.evaluation.searches import (
    INDEXED,
    MeasuredModel,
    Pair,
    Search,
    all_pairs,
    all_searches,
    measured_models,
    model_folder,
    with_embeddings,
)
from filmseek.evaluation.vector_index import temporary_indexes
from filmseek.films import count_films
from filmseek.loading.corpus import CORPUS_SHA256, CORPUS_URL
from filmseek.loading.download import DownloadError, download
from filmseek.loading.load import MINIMUM_WORDS, load
from filmseek.search.embed import (
    count_missing_embeddings,
    embed_chunks,
    embed_films,
    first_films_to_embed,
)
from filmseek.search.embedder import PiecesEmbedder, embedder_for, get_embedder
from filmseek.search.search import EmbeddingsMissingError
from filmseek.search.tables import EmbeddingTable
from filmseek.search.voyage import (
    BATCH_CHARACTERS,
    BATCH_FILMS,
    VOYAGE_MODEL,
    VoyageEmbedder,
    VoyageError,
)
from filmseek.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="filmseek")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="bring the database schema up to date")
    commands.add_parser("load", help="download the films and load them into the database")
    embed_parser = commands.add_parser("embed", help="make the embeddings that films still miss")
    embed_parser.add_argument(
        "--limit", type=positive_number, metavar="N", help="embed at most N films"
    )
    evaluate_parser = commands.add_parser(
        "evaluate", help="measure every kind of search with the test queries"
    )
    evaluate_parser.add_argument(
        "--save",
        action="store_true",
        help=f"also write the results to {EXPECTED_FILMS_RESULTS}/ and {FOUND_FILMS_RESULTS}/",
    )
    add_judge_found_films(commands.add_parser("judge-found-films", help="have results judged"))
    add_rerank(commands.add_parser("rerank", help="measure Claude models as re-rankers"))
    arguments = parser.parse_args()

    match arguments.command:
        case "migrate":
            run_migrate()
        case "load":
            run_load()
        case "embed":
            run_embed(arguments.limit)
        case "evaluate":
            run_evaluate(arguments.save)
        case "judge-found-films" if arguments.step == "prepare":
            run_prepare(arguments.queries, arguments.discard)
        case "judge-found-films":
            run_record(arguments.judge)
        case "rerank" if arguments.step == "prepare":
            run_rerank_prepare(arguments.discard)
        case "rerank":
            run_rerank_record()
        case _:
            parser.error(f"unknown command: {arguments.command}")


def add_judge_found_films(parser: argparse.ArgumentParser) -> None:
    steps = parser.add_subparsers(dest="step", required=True)
    prepare_parser = steps.add_parser(
        "prepare", help="write a packet for the judges for every comparison without a valid verdict"
    )
    prepare_parser.add_argument(
        "--queries",
        type=positive_number,
        metavar="N",
        help="only for the first N queries that need a verdict, evenly from the categories",
    )
    prepare_parser.add_argument(
        "--discard", action="store_true", help="drop answers that are not recorded"
    )
    record_parser = steps.add_parser(
        "record", help=f"add the judges' answers to {JUDGE_ANSWERS_FILE}"
    )
    record_parser.add_argument(
        "--judge", required=True, metavar="MODEL", help="the model that judged"
    )


def add_rerank(parser: argparse.ArgumentParser) -> None:
    steps = parser.add_subparsers(dest="step", required=True)
    prepare_parser = steps.add_parser(
        "prepare", help=f"write the first {CANDIDATES} films of hybrid search for every query"
    )
    prepare_parser.add_argument(
        "--discard", action="store_true", help="drop answers that are not recorded"
    )
    steps.add_parser("record", help="check the answers and transcripts, and save the results")


def positive_number(text: str) -> int:
    number = int(text)
    if number < 1:
        # argparse turns a ValueError into a message about this argument.
        raise ValueError
    return number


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


def run_embed(limit: int | None) -> None:
    embedder = get_embedder()
    with connect(get_settings().database_url) as connection:
        if isinstance(embedder, VoyageEmbedder):
            embed_with_voyage(connection, embedder, limit)
        else:
            embed_locally(connection, embedder, limit)


def embed_locally(
    connection: psycopg.Connection, embedder: PiecesEmbedder, limit: int | None
) -> None:
    pieces: EmbeddingTable = "film_chunk_embeddings"
    chosen = None
    if limit is not None:
        chosen = first_films_to_embed(connection, embedder.model, [embedder.table, pieces], limit)
    films = count_missing_embeddings(connection, embedder.model, embedder.table, chosen)
    print(f"{films:,} films to embed whole with {embedder.model}")
    print_progress(films, embed_films(connection, embedder, film_ids=chosen))
    # Second, because the first piece of every film reuses the embedding made above.
    films = count_missing_embeddings(connection, embedder.model, pieces, chosen)
    print(f"{films:,} films to embed in pieces")
    print_progress(films, embed_chunks(connection, embedder, film_ids=chosen))


def embed_with_voyage(
    connection: psycopg.Connection, embedder: VoyageEmbedder, limit: int | None
) -> None:
    chosen = None
    if limit is not None:
        chosen = first_films_to_embed(connection, embedder.model, [embedder.table], limit)
    films = count_missing_embeddings(connection, embedder.model, embedder.table, chosen)
    print(f"{films:,} films to embed whole with {embedder.model}")
    batches = embed_films(connection, embedder, BATCH_FILMS, BATCH_CHARACTERS, chosen)
    try:
        print_progress(films, batches)
    except VoyageError as error:
        sys.exit(str(error))
    finally:
        # Also after an error, because the batches before it were counted.
        print(f"Voyage counted {embedder.tokens:,} tokens")


def print_progress(total: int, batches: Iterator[int]) -> None:
    done = 0
    start = time.monotonic()
    for batch in batches:
        done += batch
        per_second = done / (time.monotonic() - start)
        minutes_left = (total - done) / per_second / 60
        print(f"{done:,} of {total:,}, {per_second:.1f} per second, {minutes_left:.0f} min left")


def run_evaluate(save: bool) -> None:
    with connect(get_settings().database_url) as connection:
        try:
            queries = read_queries(EXPECTED_FILMS_QUERIES_FILE)
            check_films_exist(connection, queries)
            models, left_out = usable_models(connection)
            if save and left_out:
                sys.exit("Nothing was measured: --save needs the embeddings of every model")
            searches, pairs = all_searches(models), all_pairs(models)
            print("Building the vector indexes, which are removed at the end")
            with temporary_indexes(connection):
                outcomes = evaluate_all(connection, queries, searches)
            for name, group in outcomes.items():
                print_evaluation(name, group)
            print_index_comparison(outcomes)
            verdicts = judged_comparisons(connection, pairs)
            print_verdicts(verdicts)
        except (QueriesError, EmbeddingsMissingError) as error:
            sys.exit(str(error))
        films = count_films(connection)

    # Only now, so that all the files come from one complete run.
    if save:
        now = datetime.now(UTC)
        files = save_results(EXPECTED_FILMS_RESULTS, now, films, searches, outcomes)
        files += save_comparisons(FOUND_FILMS_RESULTS, now, films, pairs, verdicts)
        # Last, so that the list never names a model whose files are not there.
        save_models(MODELS_FILE, models)
        print(f"\nSaved the results to {', '.join(str(file) for file in files)}")


def usable_models(
    connection: psycopg.Connection,
) -> tuple[list[MeasuredModel], list[MeasuredModel]]:
    """The models to measure, and those that are left out because they have no embeddings."""
    models = measured_models()
    usable = with_embeddings(connection, models)
    left_out = [model for model in models if model not in usable]
    for model in left_out:
        print(f"Leaving out {model.name}, because no film has an embedding of it")
    return usable, left_out


def judged_comparisons(connection: psycopg.Connection, pairs: list[Pair]) -> list[Verdict]:
    """Compare the searches as they are now, with the verdicts that are still valid."""
    queries = read_comparison_queries(FOUND_FILMS_QUERIES_FILE)
    comparisons = compare_searches(connection, queries, pairs)
    return decide(comparisons, read_judgements(JUDGE_ANSWERS_FILE))


def packets_directory() -> Path:
    # In the data directory, which Git ignores, because the packets contain plots.
    return get_settings().data_directory / "judge-found-films"


def run_prepare(queries: int | None, discard: bool) -> None:
    with connect(get_settings().database_url) as connection:
        try:
            models, _ = usable_models(connection)
            verdicts = judged_comparisons(connection, all_pairs(models))
            comparisons = still_to_judge(verdicts, queries)
            prepare(connection, packets_directory(), comparisons, random.Random(), discard)
        except (EmbeddingsMissingError, JudgingError) as error:
            sys.exit(str(error))
    left = len(still_to_judge(verdicts)) - len(comparisons)
    print(f"Wrote {len(comparisons)} packets for each of the two rounds to {packets_directory()}/")
    print(f"{left} more comparisons need a verdict")


def run_record(judge: str) -> None:
    try:
        count = record(packets_directory(), JUDGE_ANSWERS_FILE, judge, datetime.now(UTC).date())
    except JudgingError as error:
        sys.exit(str(error))
    print(f"Recorded {count} comparisons in {JUDGE_ANSWERS_FILE}")


def rerank_directory() -> Path:
    # In the data directory, which Git ignores, because the files contain plots.
    return get_settings().data_directory / "rerank"


def run_rerank_prepare(discard: bool) -> None:
    search = Search("hybrid", embedder_for(VOYAGE_MODEL))
    with connect(get_settings().database_url) as connection:
        try:
            queries = read_queries(EXPECTED_FILMS_QUERIES_FILE)
            check_films_exist(connection, queries)
            today = datetime.now(UTC).date()
            prepared = prepare_rerank(
                connection, rerank_directory(), queries, search, today, random.Random(), discard
            )
        except (QueriesError, EmbeddingsMissingError, RerankError) as error:
            sys.exit(str(error))
    print(f"Wrote the films of {len(prepared.queries)} queries to {rerank_directory()}/")


def run_rerank_record() -> None:
    search_file = EXPECTED_FILMS_RESULTS / model_folder(VOYAGE_MODEL) / "hybrid.json"
    queries = read_queries(EXPECTED_FILMS_QUERIES_FILE)
    try:
        recording = record_rerank(rerank_directory(), queries, EXPECTED_FILMS_RESULTS, search_file)
    except RerankError as error:
        sys.exit(str(error))
    print_reranking(recording)
    print(f"\nSaved the results to {', '.join(str(file) for file in recording.files)}")


def print_reranking(recording: Recording) -> None:
    first = recording.results[0]
    rankings = {first.search: first.search_summaries}
    rankings |= {result.reranker: result.summaries for result in recording.results}
    width = max(len(name) for name in rankings) + 2
    for label in first.summaries:
        print(f"\n{label:{width}}{'recall@10':>10}{'MRR@10':>8}{'precision@10':>14}")
        for name, summaries in rankings.items():
            summary = summaries[label]
            print(
                f"{name:{width}}{summary.score.recall:10.2f}{summary.score.reciprocal_rank:8.2f}"
                f"{summary.precision:14.2f}"
            )

    print(f"\nMedian times: {first.search} takes {first.search_ms / 1000:.1f} s, and re-ranking")
    for result in recording.results:
        print(
            f"{result.reranker:{width}}{result.rerank_seconds:10.1f} s: "
            f"{result.opening_seconds:.1f} s to open the files, "
            f"{result.answering_seconds:.1f} s to think and answer"
        )
    print(
        f"\nThe {CANDIDATES} films that were re-ranked have {recording.candidate_recall:.2f} "
        "of the expected films"
    )


def print_evaluation(name: str, outcomes: list[Outcome]) -> None:
    print(f"\n{name} search, {len(outcomes)} queries; times are medians in milliseconds")
    print(
        f"{'':10}{'recall@10':>10}{'MRR@10':>8}{'precision@10':>14}"
        f"{'total':>7}{'embed':>7}{'database':>10}"
    )
    for label, group in by_category(outcomes).items():
        summary = summarise(group)
        print(
            f"{label:10}{summary.score.recall:10.2f}{summary.score.reciprocal_rank:8.2f}"
            f"{summary.precision:14.2f}"
            f"{summary.total_ms:7.0f}{summary.embedding_ms:7.0f}{summary.database_ms:10.0f}"
        )

    print("Missed:")
    for outcome in outcomes:
        if outcome.missed:
            titles = ", ".join(film.title for film in outcome.missed)
            print(f"  [{outcome.category}] {outcome.query}: {titles}")


def print_index_comparison(outcomes: dict[str, list[Outcome]]) -> None:
    # Only the first model has indexes, and it can be left out.
    measured = {indexed: exact for indexed, exact in INDEXED.items() if indexed in outcomes}
    if not measured:
        return
    print("\nThe vector index against exact search; times are median totals in milliseconds")
    print(f"{'':18}{'same top 10':>12}{'exact':>7}{'index':>7}{'change':>8}")
    for indexed, exact in measured.items():
        before = summarise(outcomes[exact]).total_ms
        after = summarise(outcomes[indexed]).total_ms
        same = agreement(outcomes[exact], outcomes[indexed])
        print(f"{exact:18}{same:12.1%}{before:7.0f}{after:7.0f}{after / before - 1:+8.0%}")


def print_verdicts(verdicts: list[Verdict]) -> None:
    print("\nJudge found films: a search wins a query when the judges prefer it in both rounds")
    # dict.fromkeys removes duplicates and, unlike a set, keeps the order.
    pairs = dict.fromkeys((item.comparison.first, item.comparison.second) for item in verdicts)
    for first, second in pairs:
        pair = of_pair(verdicts, first, second)
        winner = clear_winner(pair)
        conclusion = "no clear winner" if winner is None else f"{winner} is better"
        print(f"\n{first} against {second}, {len(pair)} queries: {conclusion}")
        # A name with a model is long.
        width = max(18, len(first) + 2, len(second) + 2)
        print(f"{'':10}{first:>{width}}{second:>{width}}{'ties':>6}{'not judged':>12}")
        for label, group in by_category(pair).items():
            counts = tally(group)
            print(
                f"{label:10}{counts.first_wins:{width}}{counts.second_wins:{width}}"
                f"{counts.ties:6}{counts.not_judged:12}"
            )

    agree, judged = count_agreements(verdicts)
    print(f"\nBoth rounds gave the same answer in {agree} of {judged} judged comparisons")
