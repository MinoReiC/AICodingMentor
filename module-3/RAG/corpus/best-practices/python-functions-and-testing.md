# Python — Tham số mặc định và kiểm thử hàm

## Tham số mặc định có thể thay đổi

Python tính giá trị mặc định khi định nghĩa hàm. Nếu mặc định là một list
và thân hàm gọi `append`, các lần gọi bỏ qua đối số có thể dùng chung list.
Dùng `None` làm mặc định và tạo list mới bên trong nếu `None` biểu thị
việc người gọi chưa truyền giá trị.

```python
def collect(item, items=None):
    if items is None:
        items = []
    items.append(item)
    return items
```

## Kiểm thử dữ liệu biên

Với hàm trên, gọi hai lần với đầu vào khác nhau và không truyền `items`.
Hai kết quả phải độc lập. Viết thêm ca truyền list rỗng để xác nhận hàm nhận
đúng đối tượng của người gọi. Set up dữ liệu riêng cho mỗi ca kiểm thử để ca
này không vô tình phụ thuộc vào trạng thái do ca trước để lại.

[source]: https://docs.python.org/3/tutorial/controlflow.html#default-argument-values
