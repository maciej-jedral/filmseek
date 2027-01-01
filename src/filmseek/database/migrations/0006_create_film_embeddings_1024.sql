-- For models that give 1,024 numbers, which a vector(384) column cannot hold.
CREATE TABLE film_embeddings_1024 (
    film_id integer NOT NULL REFERENCES films ON DELETE CASCADE,
    model text NOT NULL,
    -- halfvec keeps each number in two bytes instead of four. PLAIN keeps the whole vector in the
    -- row; Postgres would otherwise move it to another table, which makes reading all of them slow.
    embedding halfvec(1024) STORAGE PLAIN NOT NULL,
    PRIMARY KEY (film_id, model)
);

-- The trigger of migration 0004 calls this function, so it now covers this table as well.
CREATE OR REPLACE FUNCTION remove_outdated_embeddings() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM film_embeddings WHERE film_id = new.id;
    DELETE FROM film_chunk_embeddings WHERE film_id = new.id;
    DELETE FROM film_embeddings_1024 WHERE film_id = new.id;
    RETURN NULL;
END
$$;
