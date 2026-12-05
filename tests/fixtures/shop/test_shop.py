from shop import handle_divide


def test_health_style_call_works():
    status, body = handle_divide({"a": ["6"], "b": ["3"]})
    assert status == 200
    assert body["result"] == 2


def test_divide_by_zero_is_a_client_error():
    # Currently FAILS: the bug is not handled.
    status, body = handle_divide({"a": ["1"], "b": ["0"]})
    assert status == 400
    assert "error" in body
