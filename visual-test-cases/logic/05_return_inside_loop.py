def collect_even(values):
    result = []
    for value in values:
        if value % 2 == 0:
            result.append(value)
            return result
    return result


print(collect_even([2, 4, 6]))