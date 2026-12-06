package sample.orders;

import java.util.List;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/test")
public class FailureCasesController {
    private final List<String> items = List.of("first");

    @GetMapping("/health")
    public String health() {
        return "ok";
    }

    @GetMapping("/items/{index}")
    public String itemAt(@PathVariable int index) {
        return items.get(index);
    }

    @GetMapping("/ratio")
    public int ratio(@RequestParam int successes, @RequestParam int total) {
        return successes / total;
    }

    @PostMapping("/amount")
    public int parseAmount(@RequestBody AmountRequest request) {
        return Integer.parseInt(request.amount());
    }

    public record AmountRequest(String amount) {}
}
