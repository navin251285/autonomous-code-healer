# The same app, tested with unittest instead of pytest: a different runner and output format.
import unittest

from shop import handle_divide


class ShopTests(unittest.TestCase):
    def test_divide_ok(self):
        status, body = handle_divide({"a": ["6"], "b": ["3"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["result"], 2)

    def test_divide_by_zero_is_a_client_error(self):
        # Currently FAILS: the bug is not handled.
        status, body = handle_divide({"a": ["1"], "b": ["0"]})
        self.assertEqual(status, 400)
        self.assertIn("error", body)
