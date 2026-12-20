
import pytest

from ai_engine.services.analysis.external.database_analyzer import (
    DatabaseAnalyzer,
)


@pytest.mark.parametrize(
    ("language", "code", "expected"),
    [
        (
            "python",
            """
import sqlite3

conn = sqlite3.connect("app.db")
cursor = conn.cursor()
cursor.execute("SELECT * FROM users")
cursor.execute("INSERT INTO users VALUES (1)")
conn.commit()
conn.close()
""",
            ["connect", "select", "insert", "commit", "close"],
        ),
        (
            "java",
            """
import java.sql.*;

class Demo {
    void test() throws Exception {
        Connection conn =
            DriverManager.getConnection("jdbc:mysql://localhost/db");

        Statement stmt = conn.createStatement();
        ResultSet rs = stmt.executeQuery("SELECT * FROM users");
        stmt.executeUpdate("DELETE FROM users");
        conn.close();
    }
}
""",
            ["connect", "select", "delete", "close"],
        ),
        (
            "cpp",
            """
void test() {
    db.connect("localhost");
    db.execute("SELECT * FROM users");
    db.query("INSERT INTO users VALUES (1)");
    db.close();
}
""",
            ["connect", "select", "insert", "close"],
        ),
        (
            "javascript",
            """
const mysql = require("mysql2");

const connection = mysql.createConnection({host: "localhost"});
connection.query("SELECT * FROM users", callback);
connection.execute("INSERT INTO users VALUES (?)", [1]);
connection.end();
""",
            ["connect", "select", "insert", "close"],
        ),
    ],
)
def test_detect_database_operations(language, code, expected):
    result = DatabaseAnalyzer(language).analyze(code)

    actual = [
        operation.operation
        for operation in result.operations
    ]

    assert actual == expected
    assert result.has_database_operations


def test_classify_sql_operations():
    analyzer = DatabaseAnalyzer("python")

    assert analyzer._classify_query("SELECT * FROM users") == "select"
    assert analyzer._classify_query("INSERT INTO users VALUES (1)") == "insert"
    assert analyzer._classify_query("UPDATE users SET name = 'A'") == "update"
    assert analyzer._classify_query("DELETE FROM users") == "delete"


def test_no_database_operations():
    result = DatabaseAnalyzer("python").analyze(
        """
def add(a, b):
    return a + b
"""
    )

    assert result.operations == []
    assert not result.has_database_operations


def test_unsupported_language():
    with pytest.raises(ValueError):
        DatabaseAnalyzer("go")
