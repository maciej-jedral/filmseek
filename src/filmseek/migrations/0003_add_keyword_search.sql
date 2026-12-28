-- Postgres keeps this column up to date by itself. A tsvector is the list of a text's words, reduced
-- to their stems ("adopts" and "adopted" become "adopt") and without words such as "the".
-- The letters are weights: ts_rank counts a word in the title (A) 2.5 times as much as one in the
-- plot (B).
ALTER TABLE films ADD COLUMN search_text tsvector NOT NULL GENERATED ALWAYS AS (
    setweight(to_tsvector('english', title), 'A') || setweight(to_tsvector('english', plot), 'B')
) STORED;

-- Lists the films for each word, like the index of a book.
CREATE INDEX films_search_text ON films USING gin (search_text);
