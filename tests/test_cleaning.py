import pytest

from filmseek.loading.cleaning import clean_plot, clean_text


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        # Entities, including one that hides a marker
        ("Tom&nbsp;&mdash; or &#34;Tommy&#34;", 'Tom — or "Tommy"'),
        ("It ends.&#60;ref&#62;A book&#60;/ref&#62; Or not.", "It ends. Or not."),
        # Closed templates, also inside each other
        ("the one and only{{what}} for him", "the one and only for him"),
        ("He dies.{{cite web|title={{lang|fr|Mort}}|url=x}} The end.", "He dies. The end."),
        # Closed refs
        ('Ann leaves.<ref name="a"/> Bob stays.<ref>Page 3</ref>', "Ann leaves. Bob stays."),
        # Files: the caption stays, with or without the closing brackets
        (
            "[[Image:U2Linear.png|thumb|left|He burns his bike]] and runs",
            "He burns his bike and runs",
        ),
        ("[[File:Goodman 1989.jpg|thumb|left|The role was written", "The role was written"),
        # Closed links
        ("Mott [[Mott the Hoople]] and [[The Band|a band]]", "Mott Mott the Hoople and a band"),
        # Markers that never close: only the marker goes
        (
            "Bhavani ([[Sneha , an honest police officer",
            "Bhavani ( Sneha , an honest police officer",
        ),
        ("It ends {{cite web and more", "It ends cite web and more"),
        ("She sings }} and ]] leaves", "She sings and leaves"),
        # A ref that never closes, followed much later by an unrelated tag
        (
            "Fear.<ref name Doa | work TV.com }} He is shot. He falls.</ref> The end.",
            "Fear. name Doa | work TV.com He is shot. He falls. The end.",
        ),
    ],
)
def test_clean_plot(raw: str, cleaned: str) -> None:
    assert clean_plot(raw) == cleaned


def test_clean_text_decodes_entities() -> None:
    assert (
        clean_text("Uuno Turhapuro &ndash; This Is My Life") == "Uuno Turhapuro – This Is My Life"
    )
