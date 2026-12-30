// Case 8 (C++): Null pointer dereference, uninitialized variable, dangling reference
// Test C++ AST + giải thích lỗi con trỏ và biến chưa khởi tạo.

#include <iostream>

int computeDiscountedTotal(int price, int* couponPercent) {
    int total; // Bug 1: biến cục bộ chưa khởi tạo (indeterminate value)
    if (price > 0) {
        total = price;
    }
    // Bug 2: dereference couponPercent mà chưa kiểm tra nullptr
    int discount = (*couponPercent * total) / 100;
    return total - discount;
}

int* createLocalNumber() {
    int localValue = 42;
    // Bug 3: trả về địa chỉ của biến cục bộ trên stack (dangling pointer)
    return &localValue;
}
