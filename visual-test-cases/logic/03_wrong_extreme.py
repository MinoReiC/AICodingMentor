def maximum(values):
    result = 0
    for value in values:
        if value > result:
            result = value
    return result


print(maximum([-5, -2, -9]))