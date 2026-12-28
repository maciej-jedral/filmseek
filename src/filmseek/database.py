import psycopg


def connect(database_url: str) -> psycopg.Connection:
    """Open a connection. Use it in a `with` block, which closes it at the end."""
    # Without autocommit, psycopg starts a transaction at the first query and holds it open. With
    # it, each statement stands alone, and `with connection.transaction()` groups several.
    return psycopg.connect(database_url, autocommit=True, connect_timeout=2)
