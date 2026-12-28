from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException

from filmseek.database import connect
from filmseek.settings import Settings, get_settings

app = FastAPI(title="filmseek", description="Search films by meaning.")


@app.get("/health", responses={503: {"description": "The database does not answer"}})
def health(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, str]:
    try:
        with connect(settings.database_url) as connection:
            connection.execute("SELECT 1")
    except psycopg.OperationalError as error:
        raise HTTPException(status_code=503, detail="The database does not answer") from error
    return {"status": "ok"}
