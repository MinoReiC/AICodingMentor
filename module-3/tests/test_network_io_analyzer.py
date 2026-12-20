
import pytest

from ai_engine.services.analysis.external import NetworkIOAnalyzer


def test_python_http_and_socket():
    analyzer = NetworkIOAnalyzer("python")

    result = analyzer.analyze(
        """
import requests
response = requests.get("https://example.com")
requests.post("https://example.com/api", json={})
sock.connect(("localhost", 8080))
sock.send(data)
sock.recv(1024)
""",
        relative_path="main.py",
    )

    operations = [item.operation for item in result.operations]

    assert operations.count("http_request") == 2
    assert "connect" in operations
    assert "send" in operations
    assert "receive" in operations

    http_operations = [
        item for item in result.operations
        if item.operation == "http_request"
    ]
    assert http_operations[0].target == "https://example.com"
    assert http_operations[0].protocol == "https"


def test_java_socket_operations():
    analyzer = NetworkIOAnalyzer("java")

    result = analyzer.analyze(
        """
import java.net.*;
class Demo {
    void test() throws Exception {
        Socket socket = new Socket("localhost", 8080);
        socket.connect(new InetSocketAddress("localhost", 8080));
        socket.getInputStream().read();
        socket.getOutputStream().write(1);
        ServerSocket server = new ServerSocket(8080);
        server.accept();
    }
}
""",
        relative_path="Demo.java",
    )

    operations = [item.operation for item in result.operations]

    assert "connect" in operations
    assert "receive" in operations
    assert "send" in operations
    assert "listen" in operations
    assert "accept" in operations


def test_cpp_socket_operations():
    analyzer = NetworkIOAnalyzer("cpp")

    result = analyzer.analyze(
        """
#include <sys/socket.h>
void test() {
    socket(AF_INET, SOCK_STREAM, 0);
    connect(sockfd, nullptr, 0);
    send(sockfd, data, size, 0);
    recv(sockfd, buffer, size, 0);
    listen(sockfd, 10);
    accept(sockfd, nullptr, nullptr);
}
""",
        relative_path="main.cpp",
    )

    operations = [item.operation for item in result.operations]

    assert "unknown" in operations
    assert "connect" in operations
    assert "send" in operations
    assert "receive" in operations
    assert "listen" in operations
    assert "accept" in operations


def test_javascript_network_operations():
    analyzer = NetworkIOAnalyzer("javascript")

    result = analyzer.analyze(
        """
fetch("https://example.com");
axios.get("https://example.com/api");
socket.connect(8080);
socket.write("hello");
socket.on("data", callback);
server.listen(3000);
""",
        relative_path="main.js",
    )

    operations = [item.operation for item in result.operations]

    assert operations.count("http_request") == 2
    assert "connect" in operations
    assert "send" in operations
    assert "receive" in operations
    assert "listen" in operations


def test_http_protocol_detection():
    analyzer = NetworkIOAnalyzer("javascript")

    result = analyzer.analyze(
        """
fetch("https://example.com");
fetch("http://example.org");
"""
    )

    protocols = [
        item.protocol
        for item in result.operations
        if item.operation == "http_request"
    ]

    assert protocols == ["https", "http"]


def test_line_offset_and_relative_path():
    analyzer = NetworkIOAnalyzer("python")

    result = analyzer.analyze(
        'requests.get("https://example.com")\n',
        relative_path="src/client.py",
        line_offset=15,
    )

    assert len(result.operations) == 1
    assert result.operations[0].location.start_line == 15
    assert result.operations[0].location.relative_path == "src/client.py"


def test_empty_source():
    analyzer = NetworkIOAnalyzer("python")

    result = analyzer.analyze("")

    assert result.operations == []
    assert result.has_network_io is False


def test_unsupported_language():
    with pytest.raises(ValueError):
        NetworkIOAnalyzer("ruby")


def test_invalid_line_offset():
    analyzer = NetworkIOAnalyzer("python")

    with pytest.raises(ValueError):
        analyzer.analyze("requests.get('https://example.com')", line_offset=0)
