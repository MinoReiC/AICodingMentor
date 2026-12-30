// Case 5 (Java): NullPointerException, IndexOutOfBoundsException, ArithmeticException
// Test phân tích AST Java, trích dẫn RAG java-debugging.md và giải thích 3 cấp độ.

import java.util.List;

public class OrderService {
    public int countItems(List<String> items) {
        // Bug: NullPointerException nếu items == null
        return items.size();
    }

    public int sumFirstN(List<Integer> numbers) {
        int total = 0;
        // Bug: IndexOutOfBoundsException ở lượt cuối (i <= numbers.size())
        for (int i = 0; i <= numbers.size(); i++) {
            total += numbers.get(i);
        }
        return total;
    }

    public int averageAmount(int totalAmount, int orderCount) {
        // Bug: ArithmeticException (/ by zero) khi orderCount == 0
        return totalAmount / orderCount;
    }

    public static void main(String[] args) {
        OrderService service = new OrderService();
        System.out.println(service.countItems(null));
    }
}
