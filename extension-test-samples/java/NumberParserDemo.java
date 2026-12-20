// Case 6 (Java): NumberFormatException & ConcurrentModificationException
// Test bôi đen từng phương thức để nhận gợi ý -> giải thích -> bản sửa Java hợp lệ cú pháp.

import java.util.ArrayList;
import java.util.List;

public class NumberParserDemo {
    public int parseUserAge(String rawInput) {
        // Bug: NumberFormatException nếu rawInput chứa khoảng trắng, rỗng hoặc chữ
        return Integer.parseInt(rawInput);
    }

    public List<String> removeEmptyEntries(List<String> entries) {
        // Bug: ConcurrentModificationException khi xóa phần tử trong vòng for-each
        for (String item : entries) {
            if (item == null || item.isEmpty()) {
                entries.remove(item);
            }
        }
        return entries;
    }

    public static void main(String[] args) {
        NumberParserDemo demo = new NumberParserDemo();
        List<String> list = new ArrayList<>();
        list.add("ok");
        list.add("");
        System.out.println(demo.removeEmptyEntries(list));
    }
}
