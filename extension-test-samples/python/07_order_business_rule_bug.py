# Case 15 (Business Logic Audit — Kiểm tra theo Tài liệu Cá nhân RAG):
# Code này CHẠY KHÔNG BÁO LỖI (không crash, không exception), nhưng VI PHẠM quy tắc nghiệp vụ trong:
#   extension-test-samples/business-docs/order_business_rules.md
#
# Các lỗi nghiệp vụ cố tình cài trong hàm calculate_order_total:
# 1. VIP dưới 1,000,000 vẫn bị giảm 15% (theo tài liệu dưới 1,000,000 chỉ giảm 10%).
# 2. Không chặn trần giảm giá tối đa 30% nên extra_coupon có thể đẩy giảm giá > 30% hoặc âm tiền.
# 3. Đơn CANCELLED vẫn bị cộng phí vận chuyển 30,000 VND (theo tài liệu phải trả về 0).
# 4. Ngưỡng miễn phí ship phải tính trên tổng SAU giảm (>= 500,000), không phải tổng TRƯỚC giảm.

def calculate_order_total(subtotal, tier, extra_coupon_rate=0.0, status="ACTIVE"):
    discount_rate = 0.0
    if tier == "VIP":
        discount_rate = 0.15
    elif tier == "STANDARD":
        discount_rate = 0.05

    total_discount_rate = discount_rate + extra_coupon_rate
    discounted_total = subtotal * (1 - total_discount_rate)

    shipping_fee = 0 if subtotal >= 500000 else 30000
    if status == "CANCELLED":
        return shipping_fee

    return discounted_total + shipping_fee
