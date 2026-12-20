def factorial(number):
    result = 1
    for value in range(1, number):
        result *= value
    return result


print(factorial(5))