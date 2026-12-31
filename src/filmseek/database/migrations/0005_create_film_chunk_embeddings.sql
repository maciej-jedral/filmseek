-- The model reads only the start of a long plot, so a long plot is also embedded in pieces. A film
-- that fits the model has one piece. The pieces of a film are always written together.
CREATE TABLE film_chunk_embeddings (
    film_id integer NOT NULL REFERENCES films ON DELETE CASCADE,
    model text NOT NULL,
    -- The order of the pieces in the plot, from 0.
    position smallint NOT NULL,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (film_id, model, position)
);

-- The trigger of migration 0004 calls this function, so it now removes the pieces as well.
CREATE OR REPLACE FUNCTION remove_outdated_embeddings() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM film_embeddings WHERE film_id = new.id;
    DELETE FROM film_chunk_embeddings WHERE film_id = new.id;
    RETURN NULL;
END
$$;
