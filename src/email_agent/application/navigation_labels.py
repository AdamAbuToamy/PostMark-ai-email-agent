"""English output contract for new AI navigation; never translates user labels."""
import unicodedata


def require_english_navigation(value: str) -> None:
    if not any("LATIN" in unicodedata.name(c,"") for c in value):
        raise ValueError("New AI navigation names and definitions must use English")
    if any(c.isalpha() and "LATIN" not in unicodedata.name(c,"") for c in value):
        raise ValueError("New AI navigation names and definitions must use English")
