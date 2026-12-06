package sample.orders;

public record TestLogResponse(
        String requestId,
        String error,
        String message,
        String path) {
}
