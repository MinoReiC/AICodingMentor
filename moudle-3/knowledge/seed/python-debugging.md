# Python Debugging Knowledge Base

## IndexError and Off-By-One Loop Bounds (`range`, `len`, slicing)
In Python, a sequence (`list`, `tuple`, `str`) of length `n` has valid zero-based indices from `0` to `n - 1`. Calling `range(stop)` generates `0 .. stop - 1`. Using `range(len(arr) + 1)` or `while i <= len(arr)` causes an extra iteration at `i == len(arr)`, raising `IndexError: list index out of range`. Accessing `arr[0]` or `arr[-1]` on an empty list `[]` also raises `IndexError`. Fix off-by-one bounds with `range(len(arr))`, iterate directly (`for item in arr:`), or guard empty sequences before indexing.

## KeyError and Dictionary Access Patterns
Accessing `mapping[key]` when `key` is absent raises `KeyError`. Common causes include typos in key names, optional JSON payload fields, or uninitialized counters. Prefer `mapping.get(key, default)` when a key may be missing, check `if key in mapping:` before indexing, or use `collections.defaultdict` / `setdefault` for grouping. When debugging nested dictionaries, validate each level before chaining lookups.

## TypeError, NoneType, and Unexpected Argument Types
`TypeError` occurs when an operation or function receives an incompatible type—for example `TypeError: unsupported operand type(s) for +: 'int' and 'str'`, `'NoneType' object is not subscriptable`, or `'NoneType' object is not iterable`. Many `NoneType` errors happen when a function lacks an explicit `return` statement (returning `None` implicitly) or when `list.sort()` / `list.append()` (which mutate in place and return `None`) is assigned back to a variable. Check variable types and return values at call boundaries.

## AttributeError and Missing Methods or Fields
`AttributeError: 'NoneType' object has no attribute ...` indicates an object reference became `None` before attribute or method access. Trace back from the traceback line to where the object was created, returned by `dict.get()`, or parsed from external input. Guard optional values with `if obj is not None:` and verify object class types rather than silencing errors with bare `try/except`.

## ValueError and Parsing or Unpacking Failures
`ValueError` happens when an argument has the right type but an invalid value, such as `int("abc")`, `float("")`, `math.sqrt(-1)`, or `ValueError: not enough values to unpack` when destructuring a sequence whose length does not match. Validate string format (`str.isdigit()`, strip whitespace) before casting and verify sequence lengths before tuple unpacking.

## ZeroDivisionError and Empty Input Guards
`ZeroDivisionError: division by zero` or `float division by zero` occurs when a denominator evaluates to `0`, commonly when computing an average `sum(nums) / len(nums)` on an empty collection or dividing by user-supplied counts. Always check `if not items:` or `if denominator == 0:` prior to `/` or `%` operations and define explicit behavior for empty inputs.

## SyntaxError, IndentationError, and Mutable Default Arguments
`SyntaxError` and `IndentationError` are caught before runtime by Python's parser/AST. Frequent causes are missing colons `:` after `def`/`if`/`for`, unclosed parentheses or brackets on preceding lines, `=` instead of `==` in conditions, or mixing tabs and spaces. Also watch for logic bugs from mutable default arguments (`def add_item(x, items=[]):`), which share one list across calls; use `items=None` and initialize `if items is None: items = []`.

## Mutating a List While Iterating (remove, pop, del inside for)
Calling `items.remove(x)`, `items.pop(i)`, or `del items[i]` directly inside `for x in items:` runs without raising any runtime exception yet silently skips elements. Python's list iterator tracks a hidden index counter (`0, 1, 2, ...`): when an element at index `i` is removed, all subsequent elements shift left by one slot (`i + 1` moves to `i`), while the iterator still advances to `i + 1`, skipping the moved element—for example `[-1, -2, 3]` removes `-1` and skips `-2`. Checking `if not items:` does NOT fix this bug. Fix it safely by building a filtered list with a list comprehension (`[x for x in items if ...]`) or iterating over a shallow copy (`for x in items[:]:` or `items.copy()`).

## Python Verification Checklist
Reproduce the failing case with a minimal input, then test boundary inputs: empty sequence `[]` or `""`, single element `[x]`, zero/negative numbers, `None`, and typical multi-element inputs. Never claim runtime success unless tests actually ran.
