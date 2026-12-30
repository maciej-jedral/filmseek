from collections.abc import Iterator
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import StringConstraints

from filmseek.database.connection import connect
from filmseek.films import Film, find_film
from filmseek.search.embedder import Embedder, get_embedder
from filmseek.search.search import (
    EmbeddingsMissingError,
    SearchMode,
    SearchResult,
    hybrid_search,
    keyword_search,
    semantic_search,
)
from filmseek.settings import Settings, get_settings

app = FastAPI(
    title="filmseek",
    description="Search films by meaning.",
    responses={503: {"description": "The database does not answer, or films have no embedding"}},
)


def get_connection(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Iterator[psycopg.Connection]:
    """Open a connection for one request; FastAPI runs the part after `yield` when it is over."""
    with connect(settings.database_url) as connection:
        yield connection


DatabaseConnection = Annotated[psycopg.Connection, Depends(get_connection)]

# Trimmed first, then measured. The pattern refuses the NUL character, which Postgres cannot store.
SearchText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]*$"),
    Query(description="What the film is about, in your own words"),
]


@app.exception_handler(psycopg.OperationalError)
def database_unavailable(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse({"detail": "The database does not answer"}, status_code=503)


@app.exception_handler(EmbeddingsMissingError)
def embeddings_missing(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.get("/health")
def health(connection: DatabaseConnection) -> dict[str, str]:
    connection.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/search")
def search(
    connection: DatabaseConnection,
    embedder: Annotated[Embedder, Depends(get_embedder)],
    q: SearchText,
    # The owner's choice after both search tests; evaluation/README.md gives the reason.
    mode: SearchMode = SearchMode.HYBRID,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[SearchResult]:
    match mode:
        case SearchMode.KEYWORD:
            return keyword_search(connection, q, limit)
        case SearchMode.SEMANTIC:
            return semantic_search(connection, embedder, q, limit)
        case SearchMode.HYBRID:
            return hybrid_search(connection, embedder, q, limit)


@app.get("/films/{film_id}", responses={404: {"description": "No film has this id"}})
def get_film(film_id: int, connection: DatabaseConnection) -> Film:
    film = find_film(connection, film_id)
    if film is None:
        raise HTTPException(status_code=404, detail="No film has this id")
    return film
