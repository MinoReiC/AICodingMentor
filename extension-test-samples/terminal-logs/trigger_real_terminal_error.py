"""Case 17 (Shell Integration Auto-Capture + ANSI Strip + Secret Redaction):
Chạy trực tiếp file này trong VS Code Integrated Terminal:
    python terminal-logs/trigger_real_terminal_error.py

Kỳ vọng:
1. Terminal kết thúc với exit code 1 và in kèm mã màu ANSI + secret giả.
2. Extension tự bắt lỗi qua VS Code Shell Integration và hiện thanh "Terminal lỗi (exit 1)" trên ô chat.
3. Extension tự lọc bỏ mã ANSI và thay API_KEY / Bearer / DATABASE_URL thành [REDACTED] trước khi gửi Backend.
"""

import sys


def compute_average(total, count):
    return total / count


if __name__ == "__main__":
    # In ma mau ANSI do that + thong tin nhay cam gia lap
    sys.stderr.write("\x1b[31m[ERROR] Payment sync failed\x1b[0m\n")
    sys.stderr.write('API_KEY="sk-live_1234567890abcdef123456"\n')
    sys.stderr.write("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.fake_shell_token.sig\n")
    sys.stderr.write("DATABASE_URL=postgres://admin:secretpass@localhost:5432/coding_mentor\n")
    sys.stderr.flush()
    print(compute_average(100, 0))
