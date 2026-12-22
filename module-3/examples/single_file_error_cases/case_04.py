"""Contract: average only positive values; an empty positive set returns 0.0.

For [4, -2, 8], the expected result is 6.0.
"""


def compute(numbers):
    positive = [number for number in numbers if number > 0]
    return sum(positive) / len(numbers) if positive else 0.0


print(compute([4, -2, 8]))
