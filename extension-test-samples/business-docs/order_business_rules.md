# Quy Tắc Nghiệp Vụ Tính Giá Đơn Hàng (Business Spec — Demo Upload RAG Cá Nhân)

Tài liệu mẫu để upload vào mục **Tài liệu -> + Tải lên** trong Sidebar AI Coding Mentor và dùng chế độ **Theo Tài liệu (Business Docs)** để bắt lỗi logic nghiệp vụ.

## Quy tắc 1: Giới hạn giảm giá theo hạng khách hàng
- Khách hàng thường (`STANDARD`): giảm giá tối đa **5%** tổng đơn hàng.
- Khách hàng thân thiết (`VIP`): được giảm **15%** nếu tổng đơn `>= 1,000,000 VND`; dưới `1,000,000 VND` chỉ giảm **10%**.
- Mọi mã giảm giá cộng thêm không được làm tổng mức giảm vượt quá **30%** giá trị đơn hàng ban đầu.
- Thành tiền sau giảm không bao giờ được nhỏ hơn `0`.

## Quy tắc 2: Phí vận chuyển (Shipping Fee)
- Đơn hàng có tổng sau giảm `>= 500,000 VND` được **miễn phí vận chuyển (`0 VND`)**.
- Đơn hàng dưới `500,000 VND` tính phí vận chuyển cố định `30,000 VND`.
- Đơn hàng ở trạng thái `CANCELLED` phải trả tổng thanh toán `0 VND` (không cộng phí vận chuyển).
