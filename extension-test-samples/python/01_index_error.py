# Case 1 (Python): IndexError off-by-one — Test Level 1 -> Level 2 -> Level 3 + Direct Apply / Diff View
# Hướng dẫn:
# 1. Bôi đen dòng 8–12 (chỉ hàm sum_elements) để Context Bar hiện SELECTION.
# 2. Dán câu hỏi + traceback từ terminal-logs/sample_tracebacks_and_secrets.txt vào ô chat.
# 3. Chạy Level 1 -> bấm "Giải thích sâu hơn (Level 2) ->" -> bấm "Xem giải pháp (Level 3) ->".
# 4. Bấm "Áp dụng sửa" (Direct Apply), sau đó Ctrl+Z, sửa thêm 1 dòng rồi bấm "Áp dụng sửa" lại (mở Diff View).

def sum_elements(arr):
    total = 0
    for i in range(len(arr) + 1):
        total += arr[i]
    return total


if __name__ == "__main__":
    print(sum_elements([10, 20, 30]))
