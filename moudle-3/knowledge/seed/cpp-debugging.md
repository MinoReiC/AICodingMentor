# C++ Debugging Knowledge Base

## Out-of-Bounds Array and std::vector Access
Accessing C-style arrays or `std::vector` outside `[0, size())` via `operator[]` produces undefined behavior (silent memory corruption or segmentation fault `SIGSEGV`). Off-by-one loop conditions like `for (size_t i = 0; i <= vec.size(); ++i)` read past the end at `i == vec.size()`. Always use `< size()`, range-based `for (const auto& item : vec)`, or `.at(i)` when bounds-checked `std::out_of_range` exceptions are desired during debugging. Check `vec.empty()` before calling `vec.front()` or `vec.back()`.

## Null Pointers, Dangling Pointers, and Use-After-Free
Dereferencing a `nullptr` or uninitialized pointer causes crashes (`Segmentation fault`). Returning a pointer or reference to a local stack variable creates a dangling reference once the function returns. Accessing heap memory after `delete` or modifying a `std::vector` (causing reallocation) while holding iterators or pointers into it causes use-after-free. Check pointers against `nullptr` before dereferencing and prefer smart pointers (`std::unique_ptr`, `std::shared_ptr`) or value semantics.

## Signed/Unsigned Mismatch and Integer Arithmetic Bugs
Comparing signed `int` with unsigned `std::size_t` (e.g., `vec.size()`) can produce subtle bugs: an empty vector with `vec.size() - 1` wraps around to `SIZE_MAX` (unsigned underflow), and `for (size_t i = n - 1; i >= 0; --i)` is an infinite loop because `size_t` is never negative. Division by zero (`a / 0`) in integers is undefined behavior. Watch for signed integer overflow and compile with `-Wall -Wextra -Wsign-conversion`.

## Uninitialized Variables and Memory Leaks
Reading uninitialized local primitive variables (`int sum;`) yields indeterminate values and undefined behavior. Always initialize locals (`int sum = 0;`). Manual `new`/`delete` mismatches (`new[]` paired with `delete` instead of `delete[]`, or early `return` skipping `delete`) leak memory; prefer RAII containers (`std::vector`, `std::string`, `std::unique_ptr`).

## C++ Compiler and Linker Errors
Compiler errors (`error: expected ';'`, `was not declared in this scope`, `no matching function for call`) point to the file, line, and column. Linker errors (`undefined reference to ...`) mean a function or static member was declared in a header but its definition was omitted or not linked. Check `#include` headers, function signatures (`const` qualifiers), and missing `return` statements in non-void functions.

## C++ Verification with Sanitizers
Compile with warnings enabled (`-Wall -Wextra -Werror`) and run tests with AddressSanitizer and UndefinedBehaviorSanitizer (`-fsanitize=address,undefined`) to catch out-of-bounds reads, use-after-free, and signed overflow. State runtime results only after executing compiled tests.
