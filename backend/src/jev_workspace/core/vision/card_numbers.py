"""Card-number extraction and structural checks; never reconstruct missing digits."""
import re

_RUN = re.compile(r"[0-9](?:[0-9 \t-]*[0-9])?")


def numbers_in_text(text):
    for match in _RUN.finditer(text):
        value = re.sub(r"[ \t-]", "", match.group(0))
        if 13 <= len(value) <= 19:
            yield value


def valid_card_number(value):
    if not value.isascii() or not value.isdigit() or not 16 <= len(value) <= 19:
        return False
    total = 0
    for index, char in enumerate(reversed(value)):
        digit = int(char) * (2 if index % 2 else 1)
        total += digit - 9 if digit > 9 else digit
    return total % 10 == 0


def rank_card_candidates(candidates):
    best = {}
    for value, score in candidates:
        best[value] = max(score, best.get(value, 0))
    # A truncated prefix must not beat the same number with visible trailing digits.
    survivors = [(v,c) for v,c in best.items() if not any(len(w)>len(v) and w.startswith(v) and d>=0.75 for w,d in best.items())]
    return sorted(survivors, key=lambda item:(valid_card_number(item[0]), len(item[0]) >= 16, item[1]), reverse=True)
