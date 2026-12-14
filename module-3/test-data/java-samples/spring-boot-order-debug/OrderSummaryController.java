package sample.orders;

import java.math.BigDecimal;
import java.util.List;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/orders")
public class OrderSummaryController {
    @PostMapping("/summary")
    public Summary summarize(@RequestBody List<Order> orders) {
        BigDecimal paidTotal = BigDecimal.ZERO;
        long paidCount = 0;
        for (Order order : orders) {
            if (order.status().equals(OrderStatus.PAID)) {
                paidTotal = paidTotal.add(order.amount());
                paidCount++;
            }
        }
        return new Summary(orders.size(), paidTotal);
    }

    public record Order(OrderStatus status, BigDecimal amount) {}

    public record Summary(long paidCount, BigDecimal paidTotal) {}

    public enum OrderStatus {
        PAID,
        PENDING,
        CANCELLED
    }
}
