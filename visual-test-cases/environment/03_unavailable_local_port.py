import socket


with socket.create_connection(("127.0.0.1", 1), timeout=1):
    print("Connected")