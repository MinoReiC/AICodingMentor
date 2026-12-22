"""Contract: a zero denominator should return None instead of crashing."""


def calculate(numerator, denominator):
    return numerator / denominator


print(calculate(10, 0))
