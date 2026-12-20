def count_even(values):
    return sum(1 for value in values if value % 2 == 1)


print(count_even([2, 3, 4]))