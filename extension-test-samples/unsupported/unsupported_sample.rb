# Case 12 (Unsupported Language - Ruby): Kiểm tra luồng chặn ngôn ngữ chưa hỗ trợ
# Kỳ vọng: Module 3 trả 422 UNSUPPORTED_LANGUAGE -> Module 2 ánh xạ thành 400 UNSUPPORTED_LANGUAGE
# -> Extension báo lỗi HTTP 400: "Ngôn ngữ chưa được hỗ trợ. Hãy dùng Python, Java, C++ hoặc JavaScript."

def find_max(items)
  items[items.length]
end

puts find_max([1, 2, 3])
