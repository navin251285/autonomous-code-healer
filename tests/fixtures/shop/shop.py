"""Request handling for the demo shop app. Kept free of HTTP so it is easy to test."""


def handle_divide(query):
    a = float(query["a"][0])
    b = float(query["b"][0])
    result = a / b  # BUG: b == 0 raises ZeroDivisionError
    return 200, {"result": result}
