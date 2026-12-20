tax_rate = 0.1


def calculate(subtotal):
    tax_rate = 0
    return subtotal * (1 + tax_rate)


print(calculate(100))