import unittest

from wayland_trace import check_wayland, PLAIN, UTF8, CUSTOM

OFFERS = [PLAIN, CUSTOM, UTF8]
SOURCE = (
    'wl_data_source#99.offer("unrelated")\n'
    'wl_data_source#42.offer("text/plain")\n'
    'wl_data_source#42.offer("application/x-avalonia-example")\n'
    'wl_data_source#42.offer("text/plain;charset=utf-8")\n'
    'wl_data_device#27.start_drag(wl_data_source#42, wl_surface#34, wl_surface#39, 20)\n'
    'wl_data_source#42.offer("text/plain")\n'
    'wl_data_source#42.offer("application/x-avalonia-example")\n'
    'wl_data_source#42.offer("text/plain;charset=utf-8")\n'
    'wl_data_source#42.offer("DELETE")\n'
    'wl_data_source#42.send("text/plain;charset=utf-8", fd 10)\n'
    'wl_data_source#42.send("application/x-avalonia-example", fd 10)\n'
    'wl_data_source#42.dnd_finished()\n'
)
TARGET = (
    'wl_data_offer#77.offer("unrelated")\n'
    'wl_data_offer#4278190080.offer("text/plain")\n'
    'wl_data_offer#4278190080.offer("application/x-avalonia-example")\n'
    'wl_data_offer#4278190080.offer("text/plain;charset=utf-8")\n'
    'wl_data_offer#4278190080.offer("DELETE")\n'
    'wl_data_device#61.enter(25, wl_surface#66, 10.0, 371.0, wl_data_offer#4278190080)\n'
    'wl_data_device#61.drop()\n'
    'wl_data_offer#4278190080.receive("text/plain;charset=utf-8", fd 125)\n'
    'wl_data_offer#4278190080.receive("application/x-avalonia-example", fd 125)\n'
    'wl_data_offer#4278190080.finish()\n'
)


class TraceTests(unittest.TestCase):
    def test_gtk_duplicate_advertisement(self):
        result = check_wayland(SOURCE, TARGET, OFFERS, UTF8)
        self.assertEqual(result["target_offers"], OFFERS + ["DELETE"])
        self.assertEqual(result["source_offers"], OFFERS * 2 + ["DELETE"])

    def test_before_control(self):
        source = SOURCE.replace('send("text/plain;charset=utf-8"', 'send("text/plain"')
        target = TARGET.replace('receive("text/plain;charset=utf-8"', 'receive("text/plain"')
        self.assertEqual(check_wayland(source, target, OFFERS, PLAIN)["received"], [PLAIN, CUSTOM])

    def test_receiver_duplicate_is_not_silently_ignored(self):
        target = TARGET.replace('wl_data_offer#4278190080.offer("DELETE")',
            'wl_data_offer#4278190080.offer("text/plain")\nwl_data_offer#4278190080.offer("DELETE")')
        with self.assertRaises(AssertionError):
            check_wayland(SOURCE, target, OFFERS, UTF8)

    def test_wrong_selected_mime_fails(self):
        with self.assertRaises(AssertionError):
            check_wayland(SOURCE, TARGET, OFFERS, PLAIN)

    def test_unrelated_completion_does_not_count(self):
        with self.assertRaises(AssertionError):
            check_wayland(SOURCE.replace("wl_data_source#42.dnd_finished()", "wl_data_source#99.dnd_finished()"),
                          TARGET, OFFERS, UTF8)

    def test_wrong_target_object_does_not_count(self):
        with self.assertRaises(AssertionError):
            check_wayland(SOURCE, TARGET.replace("wl_data_offer#4278190080.finish()", "wl_data_offer#77.finish()"),
                          OFFERS, UTF8)

    def test_wrong_offer_order_fails(self):
        with self.assertRaises(AssertionError):
            check_wayland(SOURCE, TARGET, [UTF8, CUSTOM, PLAIN], UTF8)

    def test_premature_finish_fails(self):
        target = TARGET.replace("wl_data_offer#4278190080.finish()\n", "")
        target = target.replace("wl_data_device#61.drop()\n",
            "wl_data_device#61.drop()\nwl_data_offer#4278190080.finish()\n")
        with self.assertRaises(AssertionError):
            check_wayland(SOURCE, target, OFFERS, UTF8)


if __name__ == "__main__":
    unittest.main()
