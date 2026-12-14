# Java and Spring Boot Debugging Knowledge Base

## NullPointerException (NPE) Root-Cause Tracing
`java.lang.NullPointerException` happens when code dereferences a `null` object reference (calling a method, reading a field, unboxing `Integer` to `int`, or checking `.length` on a `null` array). Read the stack trace top-down from the exact `ClassName.method(File.java:line)` to see which expression on that line can be `null`. Trace back through method parameters, repository/map lookups (`map.get(key)` returning `null`), uninitialized fields, or Spring dependency injection (`@Autowired` missing on a non-managed `new` instance). Prefer `Objects.requireNonNull`, `Optional`, or explicit null checks rather than hiding configuration bugs.

## IndexOutOfBoundsException and Collection Bounds
`IndexOutOfBoundsException` and `ArrayIndexOutOfBoundsException` occur when an index is negative (`< 0`) or `>= list.size()` / `array.length`. In loops, writing `for (int i = 0; i <= list.size(); i++)` or `i <= arr.length` causes an off-by-one access at the final iteration; use `i < list.size()` or enhanced for-each loops. Guard `.get(0)` or `subList` when collections may be empty.

## ArithmeticException and NumberFormatException
Integer division or modulo by zero (`a / 0` or `a % 0`) throws `java.lang.ArithmeticException: / by zero` (note floating-point `1.0 / 0.0` yields `Infinity` instead of throwing). Validate divisors before integer division. `NumberFormatException` is thrown by `Integer.parseInt` or `Double.parseDouble` on empty, whitespace-padded, or non-numeric strings; trim and validate inputs or handle parse failures explicitly.

## ClassCastException and ConcurrentModificationException
`ClassCastException` arises when casting an object to an incompatible runtime type (raw collections or unchecked casts). Use parameterized generics (`List<Order>`) and `instanceof` pattern matching before casting. `ConcurrentModificationException` happens when adding or removing elements from a `List` or `Set` while iterating with a `for-each` loop; use `Iterator.remove()`, `removeIf(...)`, or collect items to remove after iteration.

## Spring Boot Controller, Service, and Dependency Injection Errors
In Spring Boot applications, inspect stack traces across Controller -> Service -> Repository layers. Common bugs include: null `@RequestBody` fields when DTO validation (`@Valid`, `@NotNull`) is missing; `NullPointerException` when instantiating a `@Service` with `new` instead of constructor injection; `NoSuchBeanDefinitionException` from missing `@Service`/`@Repository` annotations or package scan mismatches; and HTTP 400/404/500 mismatches when exceptions lack a `@RestControllerAdvice` handler. Do not infer HTTP status codes solely from an exception name without reading controller mappings and exception handlers.

## Java Compilation and Syntax Errors
Common compile errors include missing semicolons `;`, mismatched braces, incompatible return types, non-static method called from static `main`, and missing `return` on a control-flow branch. Check the first compiler error line first, as cascading errors often follow an unclosed brace or missing type import.

## Java Verification Checklist
Run minimal unit tests covering `null` arguments, empty `List`/`Map`, single-element and boundary inputs (`0`, `Integer.MAX_VALUE`), and MockMvc/controller endpoint tests for Spring Boot routes before concluding a fix works.
