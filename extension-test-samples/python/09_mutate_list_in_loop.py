# Case 9 (Python — Mutating List While Iterating / No Traceback)
# Hàm này chạy KHÔNG báo exception, nhưng khi có hai số âm đứng cạnh nhau (ví dụ [-1, -2, 5]),
# scores.remove(score) làm các phần tử phía sau bị dịch chỉ số lên trước trong khi vòng lặp vẫn tiến tiếp,
# khiến số âm thứ hai bị bỏ sót.

def remove_negative_scores(scores):
    for score in scores:
        if score < 0:
            scores.remove(score)
    return scores


if __name__ == "__main__":
    print(remove_negative_scores([-1, -2, 5, -3, -4, 10]))
