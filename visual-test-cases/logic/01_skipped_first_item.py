def sum_values(values):
    total = 0
    for index in range(1, len(values)):
        total += values[index]
    return total


print(sum_values([2, 4, 6]))