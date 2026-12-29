# JavaScript Debugging Knowledge Base

## TypeError: Cannot Read Properties of undefined or null
`TypeError: Cannot read properties of undefined (reading '...')` or `null` is the most frequent JavaScript runtime error. It occurs when accessing a property or calling a method on an uninitialized variable, a missing object field, an out-of-bounds array element, or an API response whose shape differs from expectations. Inspect the stack trace line and trace where the object was created or returned. Use optional chaining (`obj?.prop`), default values (`??`), and explicit shape validation before dereferencing nested properties.

## Array Bounds, Off-By-One Loops, and NaN Logic Bugs
A JavaScript array of length `n` has indices `0` through `n - 1`. Unlike Python or Java, accessing `arr[arr.length]` in `for (let i = 0; i <= arr.length; i++)` does not immediately throw—it returns `undefined`, which later causes `NaN` in arithmetic (`total += undefined`) or `TypeError` when reading a property. Calling `arr.splice(i, 1)` inside a forward `for (let i = 0; i < arr.length; i++)` loop shifts subsequent elements left while `i` still increments, causing adjacent matching elements to be skipped; iterate backwards (`i--` / decrement `i` after `splice`) or build a new array using `.filter(...)`. Always use `i < arr.length` or `for (const item of arr)`. Also guard against type coercion bugs with `===` instead of `==` and `Number.isNaN` after `Number(...)` / `parseInt(..., 10)`.

## ReferenceError and Temporal Dead Zone (TDZ)
`ReferenceError: x is not defined` happens when referencing an undeclared identifier or mistyping a variable name, or accessing a `let`/`const` variable inside its Temporal Dead Zone before initialization (`Cannot access 'x' before initialization`). Verify declaration order, block scope (`let`/`const` vs `var`), and module imports/exports.

## Async/Await, Promises, and Race Conditions
Forgetting `await` before an async function assigns a `Promise` object instead of the resolved value, causing `TypeError` when reading fields on the Promise. Unhandled promise rejections occur when `async` calls lack `try { ... } catch (err) { ... }` or `.catch(...)`. In `Promise.all`, one rejection fails the whole batch; consider `Promise.allSettled` when partial results are acceptable. Check execution order using stack traces to separate root rejections from downstream errors.

## SyntaxError and JSON Parsing
`SyntaxError: Unexpected token` or `Unexpected end of JSON input` occurs in malformed JS syntax (missing braces, trailing/unmatched brackets, using `await` outside an `async` module/function) or when calling `JSON.parse` on empty or non-JSON strings (such as HTML error pages). Wrap `JSON.parse` in `try/catch` and verify response `content-type` and `response.ok` first.

## JavaScript Verification Checklist
Write unit tests covering empty arrays `[]`, `null`/`undefined` inputs, missing object properties, malformed JSON, and rejected Promises. Clearly distinguish static predictions from actual observed test execution.
