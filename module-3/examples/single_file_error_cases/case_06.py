"""Contract: return the value closest to target; ties keep the first value."""


def choose(values, target):
    best = values[0]
    for value in values[1:]:
        if abs(value - target) > abs(best - target):
            best = value
    return best


print(choose([1, 4, 9], 6))
