"""Catch a price, date or phone number that changed on its way through translation."""

from __future__ import annotations

import re
from collections import Counter

# \d matches every script's digits (15, १५, ೧೫) and int() reads them all.
_NUMBER = re.compile(r"\d+(?:[,.:]\d+)*")
_ORDINAL = re.compile(r"(?<![\d,.:])\d(?=[^\W\d_])")  # 3rd, 3ನೇ, 3री


def find(text: str) -> list[str]:
    """Numbers in the text as plain ASCII, without thousands separators."""
    return [
        "".join(c if c in ".:" else str(int(c)) for c in m if c != ",")
        for m in _NUMBER.findall(text)
    ]


def changed(source: str, translated: str) -> bool:
    """True if the two texts do not carry the same numbers.

    "3rd floor" may become "तीसरी मंज़िल" or the other way round, so a lone digit joined to a word
    may appear or disappear. The meaning check still looks at it.

    ponytail: compares digits only. "पंद्रह हज़ार" becoming "15,000" looks like a change, so
    we only judge when the source had digits, which is how Saaras normally writes numbers.
    """
    said, heard = Counter(find(source)), Counter(find(translated))
    lost, added = said - heard, heard - said
    ordinals = {str(int(d)) for d in _ORDINAL.findall(f"{source} {translated}")}
    return bool(said) and (bool(lost and added) or not {*lost, *added} <= ordinals)
