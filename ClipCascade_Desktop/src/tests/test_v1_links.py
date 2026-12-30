"""Cleaning a link: the rules both apps share, and what must stay byte for byte."""
import json
import os
import unittest

import v1_support
from utils import link_rules
from utils.link_cleaner import clean, is_web_address

SHARED = os.path.join(v1_support.SRC_DIR, "..", "..", "docs", "v1", "link_cleaner.json")


class TestLinkCleaner(unittest.TestCase):
    def setUp(self):
        with open(SHARED, encoding="utf-8") as source:
            self.shared = json.load(source)

    def new(self, address):
        found = clean(address)
        return found and found["new"]

    def test_the_rules_are_the_shared_ones(self):
        self.assertEqual(list(link_rules.EVERYWHERE), self.shared["everywhere"])
        self.assertEqual({site: list(names) for site, names in link_rules.SITES.items()}, self.shared["sites"])
        self.assertEqual(list(link_rules.LEAVE_ALONE), self.shared["leave_alone"])

    def test_the_shared_cases(self):
        for case in self.shared["cases"]:
            self.assertEqual(self.new(case["in"]), case["out"], case["in"])

    def test_what_stays_keeps_every_byte(self):
        for address, new in (
            ("https://a.vn/T%C3%ACm?Q=%c3%a1+b&utm_id=1&&x;y=1#%20Đoạn", "https://a.vn/T%C3%ACm?Q=%c3%a1+b&&x;y=1#%20Đoạn"),
            ("https://www.facebook.com/p?__cft__%5B0%5D=AZ&__tn__=R&id=1", "https://www.facebook.com/p?id=1"),
            ("HTTPS://EXAMPLE.com/?utm%5Fsource=x&A=b", "HTTPS://EXAMPLE.com/?A=b"),
            ("https://a.vn/?gclid", "https://a.vn/"),
            ("  https://a.vn/?utm_source=x\n", "https://a.vn/"),
            ("https://m.youtube.com./watch?v=1&si=2", "https://m.youtube.com./watch?v=1"),
        ):
            self.assertEqual(self.new(address), new, address)

    def test_what_is_left_alone(self):
        for address in (
            "https://a.vn/?utm_source=x#access_token=abc", "https://ten:mat-khau@a.vn/?utm_source=x",
            "https://a.vn/?utm_source=x https://b.vn", "https://a.vn/?TOKEN=1&utm_source=x", "https://[::1/?utm_source=x",
            "https://a.vn/?utmsource=x&my_utm_source=y", "https://a.vn/utm_source=x", "", "https://",
        ):
            self.assertIsNone(clean(address), address)

    def test_the_names_of_what_goes(self):
        self.assertEqual(clean("https://a.vn/?utm_source=1&fbclid=2&utm_source=3")["gone"], ["utm_source", "fbclid"])

    def test_one_address_and_nothing_else(self):
        for text, expected in (("https://a.vn", True), (" http://a.vn/x?y \n", True), ("a.vn", False), ("mailto:a@b.vn", False),
                               ("https://a.vn/a b", False), ("xem https://a.vn", False)):
            self.assertEqual(is_web_address(text), expected, text)


if __name__ == "__main__":
    unittest.main()
