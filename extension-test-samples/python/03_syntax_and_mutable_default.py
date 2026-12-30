# Case 3 (Python): SyntaxError & Mutable Default Argument
# Kiểm tra Tree-sitter AST phát hiện lỗi cú pháp (syntax_valid = false) và lỗi logic tham số mặc định.

def append_item(item, bucket=[]):
    bucket.append(item)
    return bucket


def check_positive(value)
    if value > 0
        return True
    return False
