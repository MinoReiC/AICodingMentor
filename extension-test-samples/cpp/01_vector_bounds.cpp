// Case 7 (C++): Out-of-bounds vector access & unsigned size_t underflow
// Test phân tích AST C++, trích dẫn RAG cpp-debugging.md.

#include <iostream>
#include <vector>

int sumVector(const std::vector<int>& nums) {
    int total = 0;
    // Bug 1: i <= nums.size() đọc ngoài biên ở lượt cuối (Undefined Behavior / SIGSEGV)
    for (size_t i = 0; i <= nums.size(); ++i) {
        total += nums[i];
    }
    return total;
}

void printReverse(const std::vector<int>& nums) {
    // Bug 2: size_t không bao giờ âm -> i >= 0 thành vòng lặp vô tận (và underflow khi nums rỗng!)
    for (size_t i = nums.size() - 1; i >= 0; --i) {
        std::cout << nums[i] << "\n";
    }
}
