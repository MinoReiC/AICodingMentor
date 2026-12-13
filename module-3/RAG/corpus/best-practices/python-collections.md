# Python — List, dict, set và lỗi chỉ số

## IndexError khi truy cập list

Với một list có n phần tử, chỉ số dương hợp lệ nhỏ hơn n. Ví dụ,
`items[len(items)]` gây `IndexError` vì phần tử cuối nằm ở
`len(items) - 1`. Một list rỗng cũng không có phần tử ở `items[0]`.
Python cho phép chỉ số âm để đếm từ cuối. Với list không rỗng, `items[-1]`
lấy phần tử cuối.

Khi duyệt tuần tự, dùng `for item in items`. Khi cần cả vị trí và giá trị,
dùng `enumerate(items)`. Khi xử lý chỉ số đến từ người dùng, kiểm tra miền
giá trị trước khi truy cập. Thử list rỗng, list có một phần tử và chỉ số
ở đúng biên để phát hiện lỗi lệch một đơn vị.

## Dictionary và set

`data[key]` gây `KeyError` nếu khóa vắng mặt. Dùng `key in data` khi cần
phân biệt khóa vắng và khóa có giá trị `None`. Dùng `data.get(key, default)`
khi giá trị mặc định có ý nghĩa. Dùng `set` để loại giá trị trùng hoặc kiểm tra
sự hiện diện, và dùng `dict` khi cần ánh xạ khóa sang giá trị.

[source]: https://docs.python.org/3/library/stdtypes.html
