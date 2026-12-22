"""Contract: return None when index is negative or >= the list length."""


def lookup(items, index):
    if index < 0 or index > len(items):
        return None
    return items[index]


print(lookup(["a", "b"], 2))
