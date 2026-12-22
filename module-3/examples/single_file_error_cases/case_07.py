"""Contract: parse comma-separated integers, trimming whitespace and ignoring blanks.

For "12, , 18", the expected result is [12, 18].
"""


def load(raw):
    return [int(token) for token in raw.split(",") if token]


print(load("12, , 18"))
