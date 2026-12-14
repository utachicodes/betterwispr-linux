"""Ported expectations from Tests/BetterWisprCoreTests/CoreTests.swift
(cleaner tests) and SpokenListTests.swift (isEnglish)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import cleaner


class CleanerTests(unittest.TestCase):
    def test_mid_sentence_fillers(self):
        self.assertEqual(
            cleaner.clean("The tests passed, uh, so merge it um now", "en"),
            "The tests passed, so merge it now")
        self.assertEqual(
            cleaner.clean("Rename the file uh, then reload the hmm window", "en"),
            "Rename the file then reload the window")
        self.assertEqual(
            cleaner.clean("and uh uh we can build um the export", "en"),
            "and we can build the export")

    def test_capitalize_after_sentence_initial_filler(self):
        self.assertEqual(
            cleaner.clean("Can you check the logs? um yes, and the tests too.", "en"),
            "Can you check the logs? Yes, and the tests too.")
        self.assertEqual(
            cleaner.clean("uh iPhone builds are slow", "en"), "iPhone builds are slow")

    def test_terminal_punctuation_moves_from_filler(self):
        self.assertEqual(cleaner.clean("We are done for today uh.", "en"), "We are done for today.")
        self.assertEqual(cleaner.clean("Is the build ready um?", "en"), "Is the build ready?")

    def test_mm_fillers(self):
        self.assertEqual(cleaner.clean("mm I think so", "en"), "I think so")
        self.assertEqual(cleaner.clean("Mm, that works.", "en"), "That works.")
        self.assertEqual(cleaner.clean("We could, mmm, try it", "en"), "We could, try it")
        self.assertEqual(cleaner.clean("mm-hmm, that sounds right", "en"), "mm-hmm, that sounds right")
        self.assertEqual(cleaner.clean("Cut it to 5 mm, mm, thanks", "en"), "Cut it to 5 mm, thanks")

    def test_set_off_you_know_dropped(self):
        cases = {
            "It was, you know, fine.": "It was fine.",
            "You know, I think so.": "I think so.",
            "That is what I want, you know.": "That is what I want.",
            "It works. You know, it is fast.": "It works. It is fast.",
            "That is what I want, you know": "That is what I want",
        }
        for spoken, expected in cases.items():
            self.assertEqual(cleaner.clean(spoken, "en"), expected, spoken)

    def test_you_know_kept_when_not_set_off(self):
        for text in [
            "You know the answer.", "Do you know, honestly?", "If you know, tell me.",
            "Well, you know what I mean.", "It is hard, you know?", "Do you know?",
            "Tuesday, I mean, Wednesday",
        ]:
            self.assertEqual(cleaner.clean(text, "en"), text, text)
        self.assertEqual(
            cleaner.clean("Du weißt, you know, es ist gut.", "de"),
            "Du weißt, you know, es ist gut.")

    def test_self_corrections(self):
        cases = {
            "I want to go to Ahmedabad, sorry, no, to Delhi.": "I want to go to Delhi.",
            "Let's meet at 5, no wait, at 6": "Let's meet at 6",
            "Let's meet at 5, no, at 6 pm.": "Let's meet at 6 pm.",
            "Send it to Sam, no, send it to Alex.": "Send it to Alex.",
            "Book the window seat, I mean, the aisle seat": "Book the aisle seat",
            "I live in Ahmedabad, sorry, in Delhi.": "I live in Delhi.",
            "I live in Ahmedabad sorry in Delhi": "I live in Delhi",
            "Let's meet at 5 sorry at 6.": "Let's meet at 6.",
            "Hey, I live in Delhi uh no sorry I live in Ahmedabad.": "Hey, I live in Ahmedabad.",
            "I live in Pune, sorry, no, I live in Delhi.": "I live in Delhi.",
            "So let's say I say this sentence uh I want to go to uh Mdabad, sorry, no to Dilli. Are we processing this properly":
                "So let's say I say this sentence I want to go to Dilli. Are we processing this properly",
        }
        for spoken, expected in cases.items():
            self.assertEqual(cleaner.clean(spoken, "en"), expected, spoken)

    def test_correction_lookalikes_kept(self):
        for text in [
            "I said yes to the plan, no to the budget.",
            "I can't make it, sorry, I have a meeting.",
            "Should we go, no, we should stay.",
            "I said no sorry I can't come.",
            "We booked at noon and had no wait at all.",
            "Is it at 5? No, at 6.",
            "Thanks for coming, sorry for the wait.",
            "Go to Ahmedabad, sorry, no, Delhi",
            "Thanks for coming sorry for the wait.",
            "We need to talk, sorry to interrupt.",
            "I asked about it sorry about that.",
            "I'm in the office so sorry in advance.",
            "I'll be in the office late sorry in advance.",
            "I missed the call, sorry, the train was late.",
            "Thanks for the help everyone sorry the call ran late.",
        ]:
            self.assertEqual(cleaner.clean(text, "en"), text, text)

    def test_repeated_phrases_and_stutters(self):
        self.assertEqual(cleaner.clean("Then we can we can deploy the app", "en"),
                         "Then we can deploy the app")
        self.assertEqual(cleaner.clean("I want to I want to fix the login bug", None),
                         "I want to fix the login bug")
        self.assertEqual(cleaner.clean("and then and then we shipped it", "en"),
                         "and then we shipped it")
        self.assertEqual(cleaner.clean("We we should test it", "en"), "We should test it")
        self.assertEqual(cleaner.clean("I I I think so", "en"), "I think so")

    def test_deliberate_repeats_kept(self):
        for text in [
            "Hello, hello, hello, is this on?", "I know that that works",
            "a long long time ago", "call 5 5 5 now", "dial one one two",
            "in twenty twenty five, a fifty fifty split",
            "uh-huh, that sounds right", "drinking more and more and more",
            "we tried again and again and again",
        ]:
            self.assertEqual(cleaner.clean(text, "en"), text, text)

    def test_other_languages_and_empty(self):
        self.assertEqual(cleaner.clean(" Wir treffen uns um acht Uhr ", "de"),
                         "Wir treffen uns um acht Uhr")
        self.assertEqual(cleaner.clean("uh, um... hmm", "en"), "")
        self.assertEqual(cleaner.clean("Uh, um.", None), "")
        self.assertEqual(cleaner.clean("Wir treffen uns um acht Uhr", None),
                         "Wir treffen uns um acht Uhr")
        self.assertEqual(cleaner.clean("", "en"), "")

    def test_is_english_detection_heuristic(self):
        self.assertFalse(cleaner.is_english("牛乳とパンと卵を買ってください", None))
        self.assertFalse(cleaner.is_english("Necesito comprar leche, pan y huevos por favor.", None))
        self.assertTrue(cleaner.is_english("I need to buy milk and eggs please", None))
        self.assertFalse(cleaner.is_english("Ich muss Milch und Eier kaufen", None))
        self.assertTrue(cleaner.is_english("hello there this is english", "en"))

    def test_language_code_strips_region(self):
        self.assertTrue(cleaner.is_english("anything", "en-US"))
        self.assertFalse(cleaner.is_english("anything", "pt_BR"))


if __name__ == "__main__":
    unittest.main()
