CREATE TABLE films (
    -- The Wikipedia page id, which the corpus uses to join plots and metadata.
    id integer PRIMARY KEY,
    title text NOT NULL,
    -- NULL when unknown.
    year smallint,
    genres text[] NOT NULL,
    plot text NOT NULL
);
