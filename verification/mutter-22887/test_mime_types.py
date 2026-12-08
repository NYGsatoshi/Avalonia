import unittest

from mime_types import decode_mime_types


class MimeTypesTests(unittest.TestCase):
    def test_actual_mutter_50_1_variant(self):
        offers = ["text/plain", "text/plain;charset=utf-8", "text/plain", "UTF8_STRING"]
        self.assertEqual(decode_mime_types((offers,)), offers)

    def test_documented_array(self):
        offers = ["text/plain;charset=utf-8", "text/plain"]
        self.assertEqual(decode_mime_types(offers), offers)

    def test_tuple_and_single_offer(self):
        self.assertEqual(decode_mime_types(("text/plain",)), ["text/plain"])

    def test_empty_array(self):
        self.assertEqual(decode_mime_types(([],)), [])

    def test_invalid_shapes(self):
        for value in ("text/plain", [1], [["text/plain"], ["text/html"]], [[["text/plain"]]], [""]):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    decode_mime_types(value)


if __name__ == "__main__":
    unittest.main()
