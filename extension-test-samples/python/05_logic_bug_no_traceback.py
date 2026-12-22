# Case 13 (Python — Logic Bug / No Traceback): Phân biệt lỗi LOGIC_OR_MANUAL (không có crash/traceback)
# Hướng dẫn:
# 1. Code này CHẠY KHÔNG BÁO LỖI (không ném Exception), nhưng trả kết quả sai logic nghiệp vụ.
# 2. Bôi đen hàm calculate_vip_discount (dòng 8–14), KHÔNG cần dán terminal log.
# 3. Hỏi: "Tại sao đơn hàng 1,000,000đ của khách VIP lại tính ra giá bị âm hoặc sai số tiền?"
# Kỳ vọng: Module 2 gắn parsed_error = LOGIC_OR_MANUAL, Module 3 phân tích sai công thức giảm giá ở Level 1 -> 2 -> 3.

def calculate_vip_discount(total_amount, is_vip, discount_percent):
    # Bug logic 1: dùng '=' gán nhầm hoặc cộng dồn sai, Bug logic 2: quên chia 100 cho discount_percent
    if is_vip or total_amount > 500000:
        discount = total_amount * discount_percent
        return total_amount - discount
    return total_amount


def is_valid_age_range(age):
    # Bug logic 3: dùng 'or' thay vì 'and' -> mọi số đều trả về True!
    return age >= 18 or age <= 60


if __name__ == "__main__":
    print("VIP final:", calculate_vip_discount(1000000, True, 10))
    print("Age -5 valid?:", is_valid_age_range(-5))
