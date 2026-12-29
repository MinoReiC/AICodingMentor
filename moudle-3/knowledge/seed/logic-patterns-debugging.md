# Mẫu Lỗi Logic & Runtime Kinh Điển (Evidence-Based & Dry-Run Patterns)

## Sửa đổi danh sách trực tiếp trong vòng lặp (In-place Collection Mutation While Iterating)
- Lỗi xảy ra khi vòng lặp đang duyệt tuần tự theo chỉ số nội bộ (`for score in scores`, `for i in jsArray`, `for-each` Java, hoặc iterator C++ `std::vector`), đồng thời thân vòng lặp gọi `remove()`, `pop()`, `del`, `splice()` hoặc `erase()` trực tiếp trên chính cấu trúc đó.
- Dry-run trace minh họa trên dữ liệu `[10, -5, -8, 20]`:
  - Lượt 1 (`index = 0`): giá trị `10` không bị xóa.
  - Lượt 2 (`index = 1`): giá trị `-5` thỏa điều kiện nên bị xóa khỏi mảng; ngay lập tức `-8` dịch lên vị trí `1` và `20` dịch lên vị trí `2`.
  - Lượt 3 (`index = 2`): bộ lặp vẫn tăng lên `2`, đọc thẳng `20` và nhảy cóc qua `-8` nên kết quả còn sót số âm liền kề.
- Lưu ý chẩn đoán: lỗi KHÔNG phải do thiếu kiểm tra danh sách rỗng và KHÔNG gây `IndexError` khi dùng `for x in items`; nguyên nhân là biến động chỉ số khi vừa duyệt vừa xóa.
- Hướng sửa chuẩn: lọc sang danh sách mới (list comprehension / `filter`) hoặc duyệt trên bản sao / duyệt ngược chỉ số; với Java dùng `Iterator.remove()` hoặc `removeIf()`; với C++ nhận lại iterator mới `it = vec.erase(it)`.
- Kiểm chứng: thử bộ dữ liệu có hai phần tử cần xóa đứng liền kề nhau (ví dụ hai số âm liên tiếp hoặc cả danh sách toàn số âm).

## Tham số mặc định khả biến trong Python (Mutable Default Arguments)
- Khi khai báo `def func(item, bucket=[])` hoặc `cache={}`, giá trị mặc định là danh sách hoặc từ điển được Python tạo duy nhất một lần lúc biên dịch định nghĩa hàm (`def`), không tạo lại ở mỗi lần gọi.
- Hậu quả: các lần gọi tiếp theo không truyền tham số sẽ dùng chung cùng một đối tượng vùng nhớ, làm dữ liệu của lần gọi trước rò rỉ sang lần gọi sau.
- Hướng sửa chuẩn: đặt mặc định là `None`, sau đó khởi tạo đối tượng mới bên trong thân hàm nếu giá trị truyền vào là `None`.
- Kiểm chứng: gọi hàm hai lần liên tiếp mà không truyền tham số tùy chọn và đối chiếu hai kết quả độc lập nhau.

## Lỗi lệch 1 đơn vị và vượt biên chỉ số (Off-by-One Boundary & IndexError / OutOfBounds)
- Mảng/danh sách độ dài `n` chỉ có chỉ số hợp lệ từ `0` đến `n - 1`. Vòng lặp viết `range(len(arr) + 1)` trong Python hoặc `i <= arr.length` / `i <= vec.size()` trong Java/JS/C++ sẽ truy cập vượt biên tại lượt cuối cùng (`index = n`).
- Biểu hiện runtime: `IndexError: list index out of range` (Python), `ArrayIndexOutOfBoundsException` / `IndexOutOfBoundsException` (Java), `undefined` khi truy cập ngoài mảng (JS), hoặc Undefined Behavior / Segmentation Fault (C++).
- Dry-run trace: kiểm tra giá trị biến đếm ở lượt đầu tiên (`min`) và lượt cuối cùng (`max`) đối chiếu với `len(arr) - 1`.
- Hướng sửa chuẩn: dùng cận mở `< len(arr)` / `range(len(arr))` và cân nhắc trường hợp danh sách rỗng hoặc 1 phần tử.

## Truy cập Null / Undefined trước khi kiểm tra (NullPointerException & TypeError on Null/Undefined)
- Gọi phương thức hoặc đọc thuộc tính (`.size()`, `.length`, `.strip()`, `.get(...)`) trên biến có thể mang giá trị `null`, `None` hoặc `undefined` mà chưa có nhánh bảo vệ sớm.
- Nếu có Breakpoint/DAP hoặc Traceback, kiểm tra chính xác biến nào đang mang giá trị null tại dòng gặp lỗi thay vì đoán biến khác.
- Hướng sửa chuẩn: bổ sung kiểm tra guard clause sớm ngay đầu hàm hoặc trước phép dereference, đồng thời kiểm tra giá trị trả về hợp lệ theo quy tắc nghiệp vụ.

## Tham chiếu dùng chung & sao chép nông (Reference Aliasing & Shallow Copy Side Effects)
- Phép gán `b = a` với list/dict/object chỉ sao chép tham chiếu tới cùng vùng nhớ, không tạo bản sao độc lập; mọi thay đổi trên `b` đều làm biến đổi `a`.
- Với cấu trúc lồng nhau, `.copy()` hoặc `[:]` chỉ sao chép nông tầng ngoài, phần tử con vẫn chia sẻ chung tham chiếu.
- Kiểm chứng: in `id()` (Python) hoặc kiểm tra trạng thái biến gốc sau khi hàm phụ xử lý.

## Bất đồng bộ, Closure và thiếu Await (Async/Promise Missing Await & Loop Capture)
- Quên từ khóa `await` làm biến nhận đối tượng `Promise` hoặc `coroutine` chưa hoàn thành thay vì dữ liệu thực, dẫn đến `TypeError` hoặc điều kiện logic luôn đánh giá `truthy`.
- Tạo hàm callback/lambda trong vòng lặp tham chiếu trực tiếp biến lặp dùng chung khiến tất cả callback đọc cùng giá trị cuối của vòng lặp.

## Thiếu dấu kết thúc câu lệnh / khối (SyntaxError, Missing Colon & Braces)
- Trong Python, các tiêu đề khối (`def`, `class`, `if`, `elif`, `else`, `for`, `while`, `try`, `except`, `with`) bắt buộc kết thúc bằng dấu hai chấm `:` — không tồn tại ngoại lệ tên `MissingColonError`, mọi lỗi này đều là `SyntaxError`.
- Trong Java/C++, mỗi câu lệnh đơn kết thúc bằng `;` và khối phải cân bằng ngoặc `{ }`.

## Đệ quy thiếu điều kiện dừng hoặc không hội tụ (RecursionError & StackOverflowError)
- Hàm đệ quy chạy vô hạn do thiếu điều kiện cơ sở (base case), điều kiện dừng viết sai hướng (`==` khi có thể nhảy qua giá trị), hoặc tham số gọi đệ quy không tiến gần về điểm dừng.

## Sai số dấu phẩy động và tràn số nguyên (Floating-Point Precision & Integer Division/Overflow)
- So sánh bằng trực tiếp hai số thực (`0.1 + 0.2 == 0.3`) dễ sai lệch do biểu diễn nhị phân IEEE 754; cần dùng ngưỡng sai số epsilon hoặc kiểu thập phân chính xác (`Decimal` / `BigDecimal`) với tiền tệ.
- Phép nhân hai số `int` 32-bit trong Java/C++ có thể tràn trước khi gán sang `long`/`long long` nếu không ép kiểu trước phép nhân.

## Sai lệch điều kiện biên nghiệp vụ (Business Rule Boundary & State Order Mismatch)
- Khi đối chiếu với tài liệu SRS/Business Rules, kiểm tra sát 4 điểm: ngưỡng biên (`<` vs `<=`), thứ tự kiểm tra trạng thái (ví dụ đơn hàng đã hủy phải dừng trước khi tính giảm giá/phí ship), trần tích lũy tối đa (cap), và quy tắc làm tròn tiền tệ.
