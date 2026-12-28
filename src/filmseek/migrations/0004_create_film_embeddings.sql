CREATE TABLE film_embeddings (
    film_id integer NOT NULL REFERENCES films ON DELETE CASCADE,
    model text NOT NULL,
    -- 384 is the number of dimensions the model gives; another model may need another length.
    embedding vector(384) NOT NULL,
    PRIMARY KEY (film_id, model)
);

-- An embedding describes the title and plot it was made from, so it goes when either changes.
-- A trigger, so that this holds however the film is updated.
CREATE FUNCTION remove_outdated_embeddings() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM film_embeddings WHERE film_id = new.id;
    RETURN NULL;
END
$$;

CREATE TRIGGER films_remove_outdated_embeddings
AFTER UPDATE ON films
FOR EACH ROW
WHEN ((old.title, old.plot) IS DISTINCT FROM (new.title, new.plot))
EXECUTE FUNCTION remove_outdated_embeddings();
