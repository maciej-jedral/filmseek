import html
import re

# Templates such as {{cite web | url=...}}. No braces inside, so this finds the innermost one.
CLOSED_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
# <ref name="x"/> and <ref>...</ref>; the content may not contain the start of another <ref>.
# No braces inside the tag itself: in this corpus they mean that the tag never closed, and that the
# next ">" comes after sentences of the plot.
CLOSED_REF = re.compile(
    r"<ref\b[^<>{}]*/>|<ref\b[^<>{}]*>(?:(?!<ref\b).)*?</ref\s*>", re.IGNORECASE | re.DOTALL
)
# [[File:name.jpg|thumb|left| in front of a caption. Each part ends with a "|", so the caption
# stays.
FILE_OPTIONS = re.compile(r"\[\[\s*(?:File|Image)\s*:(?:[^\[\]{}<>|]*\|)*", re.IGNORECASE)
# [[target]] or [[target|label]], innermost first. The group is the label, or the target if there
# is none.
CLOSED_LINK = re.compile(r"\[\[(?:[^\[\]|]*\|)*([^\[\]|]*)\]\]")
LEFTOVER_MARKER = re.compile(r"\{\{|\}\}|\[\[|\]\]|</?ref\b\s*/?>?", re.IGNORECASE)


def clean_text(text: str) -> str:
    """Decode HTML entities and turn every run of whitespace into one space."""
    return " ".join(html.unescape(text).split())


def clean_plot(raw: str) -> str:
    """Remove the Wikipedia markup left in a plot.

    The corpus often lost the closing half of a marker. Only complete markup is removed with its
    content; for the rest, the marker goes and the text around it stays.
    """
    text = html.unescape(raw)
    # Markup is replaced by a space, so that the words on either side of it do not join.
    text = replace_until_stable(CLOSED_TEMPLATE, " ", text)
    text = CLOSED_REF.sub(" ", text)
    text = FILE_OPTIONS.sub(" ", text)
    text = replace_until_stable(CLOSED_LINK, r"\1", text)
    text = LEFTOVER_MARKER.sub(" ", text)
    return " ".join(text.split())


def replace_until_stable(pattern: re.Pattern[str], replacement: str, text: str) -> str:
    """Replace again and again, because removing inner markup can complete the markup around it."""
    while True:
        replaced = pattern.sub(replacement, text)
        if replaced == text:
            return text
        text = replaced
