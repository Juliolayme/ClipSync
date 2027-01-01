"""What may be sensitive in a copied text, with the rules and the examples that the Android app has too."""
import json
import os
import time
import unittest

import v1_support

from utils import sensitive
from utils.sensitive_rules import RULES

DOCS = os.path.join(v1_support.SRC_DIR, "..", "..", "docs", "v1")


def shared(name):
    with open(os.path.join(DOCS, name), encoding="utf-8") as source:
        return json.load(source)


CASES = shared("sensitive_vectors.json")["cases"]


def text_of(case):
    text = case["text"] if "text" in case else "".join(case["parts"])
    return text.ljust(case.get("pad_to", 0), "x")


class TestRules(unittest.TestCase):
    def test_the_same_rules_as_the_phone(self):
        self.assertEqual(shared("sensitive_rules.json"), RULES)

    def test_every_example(self):
        for case in CASES:
            with self.subTest(case.get("what") or case.get("text")):
                self.assertEqual(sensitive.kind_of(text_of(case)), case["kind"])

    def test_half_of_the_examples_are_ordinary_texts(self):
        self.assertGreaterEqual(len(CASES), 60)
        self.assertGreaterEqual(2 * sum(case["kind"] is None for case in CASES), len(CASES))
        self.assertEqual({case["kind"] for case in CASES}, {None, "otp", "card", "key"})

    def test_no_example_looks_like_a_real_key(self):
        """Those who look for lost keys in public repositories read this file too."""
        with open(os.path.join(DOCS, "sensitive_vectors.json"), encoding="utf-8") as source:
            lines = source.read().splitlines()
        for line in lines:
            self.assertNotEqual(sensitive.kind_of(line), sensitive.KEY)

    def test_no_text_takes_long(self):
        """Made to send the patterns back and forth. Every copy waits for this."""
        for piece in ("1", "1 ", "123 ", "4242 ", "ma xac nhan ", "otp 12345a ", "otp ", "1.", "1,234,", "sk-", "sk-a-", "eyJ",
                      "a@", "-----BEGIN ", "-----BEGIN A ", "https://", " ", "\n", "don hang so ", "xoxb-1", "ma ", "ệ",
                      "la 482913 ", "otp cua ban ", "otp : ", "482913 to a ", "nhap ma 482913 ", "select a from ", "id ", "gui 4829 ",
                      "4242424242424242\n"):
            text = (piece * 4000)[:4000]
            began = time.perf_counter()
            sensitive.kind_of(text)
            self.assertLess(time.perf_counter() - began, 0.2, piece)

    def test_an_unknown_choice_is_the_careful_one(self):
        self.assertEqual(sensitive.choice(v1_support.MemoryConfig()), sensitive.HIDE)
        self.assertEqual(sensitive.choice(v1_support.MemoryConfig(sensitive_content="something")), sensitive.HIDE)
        self.assertEqual(sensitive.choice(v1_support.MemoryConfig(sensitive_content="skip")), sensitive.SKIP)


if __name__ == "__main__":
    unittest.main()
