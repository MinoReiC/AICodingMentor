# Case 2 (Python): KeyError, AttributeError (NoneType), ZeroDivisionError
# Test từng hàm riêng bằng cách bôi đen từng hàm (SELECTION) để kiểm tra RAG trích dẫn python-debugging.md.

def get_user_email(user_dict):
    # Bug: KeyError nếu dict thiếu key "email"
    return user_dict["email"].strip().lower()


def find_admin_name(users):
    # Bug: trả về None khi không tìm thấy, sau đó caller gọi .upper() -> AttributeError
    for user in users:
        if user.get("role") == "admin":
            return user.get("name")


def print_admin(users):
    name = find_admin_name(users)
    print(name.upper())


def average_score(scores):
    # Bug: ZeroDivisionError nếu scores là danh sách rỗng []
    return sum(scores) / len(scores)
