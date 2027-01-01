"""Splits plots that are too long for the model into overlapping pieces."""

from filmseek.search.embedder import PiecesEmbedder

# How many tokens a piece repeats from the one before it, so that a scene at a cut stays whole in
# one of them. A token is a word or a part of a rare word.
OVERLAP_TOKENS = 50


def film_text(title: str, plot: str) -> str:
    """The text that is embedded for a film as a whole."""
    return f"{title}\n{plot}"


def split_film(embedder: PiecesEmbedder, title: str, plot: str) -> list[str]:
    """Give the texts to embed for a film: one if the model can read it whole, otherwise pieces.

    A piece is as long as the model can read, so the first one is what the model reads of the whole.
    """
    words = plot.split()
    title_tokens = sum(embedder.count_tokens(title.split()))
    word_tokens = embedder.count_tokens(words)
    if title_tokens + sum(word_tokens) <= embedder.max_tokens:
        return [film_text(title, plot)]
    pieces = split_words(words, word_tokens, embedder.max_tokens - title_tokens, OVERLAP_TOKENS)
    return [film_text(title, piece) for piece in pieces]


def split_words(words: list[str], tokens: list[int], size: int, overlap: int) -> list[str]:
    """Split words into pieces of at most `size` tokens that overlap by at most `overlap`.

    `tokens` says how many tokens each word has. Pieces are cut between words, never inside one, so
    a word that is larger than a piece gets a piece of its own.
    """
    pieces: list[str] = []
    start = 0
    while True:
        end = start + 1
        total = tokens[start]
        while end < len(words) and total + tokens[end] <= size:
            total += tokens[end]
            end += 1
        pieces.append(" ".join(words[start:end]))
        if end == len(words):
            return pieces

        # Step back over the words to repeat, but only so far that the next piece can still hold
        # them and a new word. Otherwise it would add nothing, and this loop would never end.
        room = min(overlap, size - tokens[end])
        repeated = 0
        next_start = end
        while next_start > start + 1 and repeated + tokens[next_start - 1] <= room:
            next_start -= 1
            repeated += tokens[next_start]
        start = next_start
