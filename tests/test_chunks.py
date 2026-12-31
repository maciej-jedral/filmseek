import pytest

from filmseek.search.chunks import CHUNK_TOKENS, split_film, split_words
from tests.fake_embedder import FakeEmbedder


def test_pieces_overlap_and_the_last_one_ends_the_plot() -> None:
    words = list("abcdefghi")

    assert split_words(words, [1] * 9, size=4, overlap=1) == ["a b c d", "d e f g", "g h i"]


def test_a_word_counts_for_all_its_tokens() -> None:
    # "b" has three tokens, so it does not fit beside "a", nor within the overlap.
    assert split_words(["a", "b", "c", "d"], [2, 3, 1, 1], size=4, overlap=1) == [
        "a",
        "b c",
        "c d",
    ]


@pytest.mark.parametrize("tokens", [[9, 1, 1], [1, 9, 1], [1, 1, 9], [4, 4, 4], [3, 4, 3]])
def test_large_words_do_not_stop_the_splitting(tokens: list[int]) -> None:
    pieces = split_words(["a", "b", "c"], tokens, size=4, overlap=3)

    assert set(" ".join(pieces).split()) == {"a", "b", "c"}
    assert len(pieces) == len(set(pieces))


def test_a_film_that_fits_the_model_stays_whole() -> None:
    embedder = FakeEmbedder()
    # With the title's two words, exactly as much as the model reads.
    plot = "word " * (embedder.max_tokens - 2)

    assert split_film(embedder, "The Seal", plot) == [f"The Seal\n{plot}"]
    assert len(split_film(embedder, "The Seal", plot + "word")) == 2


def test_every_piece_starts_with_the_title_and_has_at_most_400_tokens() -> None:
    plot = " ".join(str(number) for number in range(1000))

    pieces = split_film(FakeEmbedder(), "The Seal", plot)

    assert all(piece.startswith("The Seal\n") for piece in pieces)
    assert [len(piece.split()) for piece in pieces] == [CHUNK_TOKENS, CHUNK_TOKENS, 306]
    # The second piece repeats the last 50 words of the first.
    assert pieces[0].split()[-50:] == pieces[1].split()[2:52]
