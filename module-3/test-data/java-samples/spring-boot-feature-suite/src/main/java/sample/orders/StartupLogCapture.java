package sample.orders;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(name = "test-data.capture", havingValue = "true")
public class StartupLogCapture implements ApplicationRunner {
    private static final Logger LOGGER = LoggerFactory.getLogger(StartupLogCapture.class);
    private final OrderSummaryController orders;
    private final FailureCasesController failures;
    private final ObjectMapper objectMapper;

    public StartupLogCapture(
            OrderSummaryController orders,
            FailureCasesController failures,
            ObjectMapper objectMapper) {
        this.orders = orders;
        this.failures = failures;
        this.objectMapper = objectMapper;
    }

    @Override
    public void run(ApplicationArguments arguments) throws Exception {
        List<ScenarioLog> cases = new ArrayList<>();
        capture(cases, "orders-null-status", "NullPointerException",
                "/api/orders/summary", () -> orders.summarize(List.of(
                        new OrderSummaryController.Order(null, new BigDecimal("120")),
                        new OrderSummaryController.Order(
                                OrderSummaryController.OrderStatus.PAID, new BigDecimal("30")))));
        capture(cases, "index-out-of-bounds", "IndexOutOfBoundsException",
                "/api/test/items/1", () -> failures.itemAt(1));
        capture(cases, "division-by-zero", "ArithmeticException",
                "/api/test/ratio?successes=1&total=0", () -> failures.ratio(1, 0));
        capture(cases, "invalid-number", "NumberFormatException",
                "/api/test/amount", () -> failures.parseAmount(
                        new FailureCasesController.AmountRequest("not-a-number")));
        captureLogicMismatch(cases);

        Path output = Path.of("generated", "spring-boot-error-logs.json");
        Files.createDirectories(output.getParent());
        objectMapper.writerWithDefaultPrettyPrinter().writeValue(output.toFile(),
                new TestLogBundle(Instant.now().toString(), cases));
        LOGGER.info("Đã ghi {} tình huống vào {}", cases.size(), output.toAbsolutePath());
    }

    private void capture(
            List<ScenarioLog> cases,
            String scenario,
            String expectedError,
            String endpoint,
            ThrowingAction action) {
        String requestId = UUID.nameUUIDFromBytes(
                ("module3-" + scenario).getBytes(java.nio.charset.StandardCharsets.UTF_8)).toString();
        try {
            Object result = action.run();
            cases.add(new ScenarioLog(scenario, requestId, endpoint, "ERROR", false,
                    expectedError, null, null, String.valueOf(result), null));
        } catch (Exception error) {
            StringWriter trace = new StringWriter();
            error.printStackTrace(new PrintWriter(trace));
            LOGGER.error("test_request_id={} scenario={} error_type={}",
                    requestId, scenario, error.getClass().getSimpleName(), error);
            cases.add(new ScenarioLog(scenario, requestId, endpoint, "ERROR", true,
                    expectedError, error.getClass().getSimpleName(), error.getMessage(),
                    null, trace.toString()));
        }
    }

    private void captureLogicMismatch(List<ScenarioLog> cases) {
        String scenario = "paid-count-logic";
        String requestId = UUID.nameUUIDFromBytes(
                ("module3-" + scenario).getBytes(java.nio.charset.StandardCharsets.UTF_8)).toString();
        OrderSummaryController.Summary actual = orders.summarize(List.of(
                new OrderSummaryController.Order(
                        OrderSummaryController.OrderStatus.PENDING, new BigDecimal("80")),
                new OrderSummaryController.Order(
                        OrderSummaryController.OrderStatus.PAID, new BigDecimal("30"))));
        cases.add(new ScenarioLog(scenario, requestId, "/api/orders/summary", "WARN", true,
                "Kết quả mong đợi: paidCount=1, paidTotal=30",
                "LogicMismatch", "paidCount trả về số lượng mọi đơn thay vì chỉ đơn PAID",
                null, "Kết quả thực tế: paidCount=" + actual.paidCount()
                        + ", paidTotal=" + actual.paidTotal()));
        LOGGER.warn("test_request_id={} scenario={} expected_paid_count=1 actual_paid_count={}",
                requestId, scenario, actual.paidCount());
    }

    @FunctionalInterface
    private interface ThrowingAction {
        Object run() throws Exception;
    }

    public record TestLogBundle(String generatedAt, List<ScenarioLog> cases) {}

    public record ScenarioLog(
            String scenario,
            String requestId,
            String endpoint,
            String logLevel,
            boolean reproduced,
            String expected,
            String errorType,
            String message,
            String result,
            String stackTrace) {}
}
