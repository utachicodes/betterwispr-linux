"""Ported expectations from CoreTests.swift (voiceCommands*, vocabulary*) and
SpokenListTests.swift (new line / paragraph)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import commands
from betterwispr_linux.vocabulary import VocabularyEntry, corrected_commands, hints


class VoiceCommandTests(unittest.TestCase):
    def test_punctuation_and_backtrack(self):
        cases = {
            "hello comma world": "hello, world",
            "Hello, comma, how are you": "Hello, how are you",
            "thanks add a comma see you soon": "thanks, see you soon",
            "is it done question mark": "is it done?",
            "first new line second": "first\nSecond",
            "Send it Monday. Sorry, remove that. Send it Tuesday.": "Send it Tuesday.",
            "Let's meet at 5, sorry, remove that, let's meet at 6": "Let's meet at 6",
            "Hi team. Ship it today scratch that tomorrow": "Hi team. Tomorrow",
            "Please remove that file": "Please remove that file",
            "I love the Oxford comma": "I love the Oxford comma",
            "the period ended": "the period ended",
            "Exclamatory mark.": "!",
            "Hyphen.": "-",
            "colon": ":",
            "dash": "\u2013",
        }
        for spoken, expected in cases.items():
            self.assertEqual(commands.apply(spoken), expected, spoken)

    def test_new_line_and_paragraph(self):
        self.assertEqual(
            commands.apply("Send the report to Sam today new line call the vendor"),
            "Send the report to Sam today\nCall the vendor")
        self.assertEqual(
            commands.apply("Thanks for the update new paragraph I will review the draft"),
            "Thanks for the update\n\nI will review the draft")
        self.assertEqual(
            commands.apply("We launched a new line of products last spring."),
            "We launched a new line of products last spring.")

    def test_at_the_rate_mentions(self):
        self.assertEqual(commands.apply("ping at the rate KV about it"), "ping @KV about it")
        self.assertEqual(commands.apply("ask at sign Sam"), "ask @Sam")
        self.assertEqual(commands.apply("growing at the rate of 5 percent"),
                         "growing at the rate of 5%")

    def test_is_spoken_command(self):
        self.assertFalse(commands.is_spoken_command(""))
        self.assertFalse(commands.is_spoken_command("42"))
        self.assertFalse(commands.is_spoken_command("BetterWispr"))
        self.assertTrue(commands.is_spoken_command("new line"))
        self.assertTrue(commands.is_spoken_command("hash forty two"))


class SpokenNumberTests(unittest.TestCase):
    def test_digits(self):
        cases = {
            "The budget is two hundred and fifty thousand dollars.": "The budget is 250,000 dollars.",
            "We have one hundred people and two hundred chairs.": "We have 100 people and 200 chairs.",
            "one hundred or two hundred": "100 or 200",
            "one hundred and two hundred": "100 and 200",
            "from zero to twenty seven": "from 0 to 27",
            "two or three": "2 or 3",
            "give me five minutes": "give me 5 minutes",
            "nineteen ninety nine": "1999",
            "twenty twenty six": "2026",
            "PR number four eight": "PR number 48",
            "call five five five now": "call 555 now",
            "PR number one": "PR number 1",
            "twenty one twenty second": "21 twenty second",
            "issue forty four thousand nine hundred eight": "issue 44908",
            "twenty-seven": "27",
            "Two hundred people came.": "200 people came.",
            "It cost two hundred.": "It cost 200.",
            "I waited ten minutes": "I waited 10 minutes",
            "one thousand two hundred": "1200",
            "two thousand twenty six": "2026",
            "one million two hundred thousand": "1,200,000",
            "five million": "5 million",
            "two point five million": "2.5 million",
            "The value is three point five.": "The value is 3.5.",
            "Update the changelog for zero point one point one.": "Update the changelog for 0.1.1.",
            "a hundred and fifty": "150",
            "It has one hundred K views.": "It has 100K views.",
            "Growth was ten percent this year, almost twenty five percentage.": "Growth was 10% this year, almost 25%.",
            "five percent": "5%",
            "5 percent": "5%",
            "5 per cent": "5%",
            "fifty percent.": "50%.",
            "twenty, thirty": "20, 30",
            "I have one lakh followers.": "I have 1 lakh followers.",
            "The flat costs fifty lakhs.": "The flat costs 50 lakhs.",
            "We raised two lakh fifty thousand rupees.": "We raised 2,50,000 rupees.",
            "The budget is one crore twenty lakh.": "The budget is 1,20,00,000.",
            "Revenue was two point five crore.": "Revenue was 2.5 crore.",
            "It costs twelve hundred dollars.": "It costs 1200 dollars.",
            "twenty five hundred": "2500",
            "I have over ten thousand hundred followers.": "I have over 10,000 hundred followers.",
            "Ten thousand one lakh.": "10,000 1 lakh.",
            "five thousand million": "5000 million",
        }
        for spoken, expected in cases.items():
            self.assertEqual(commands.apply(spoken), expected, spoken)

    def test_unchanged(self):
        for text in [
            "one of them", "no one", "at one point we", "at one point we left",
            "a hundred times", "a thousand thanks", "what percentage of users",
            "twenty first century", "call 5 5 5 now", "fifty fifty",
            "eleven thirty", "meet at two thirty", "ten fifteen", "two three days",
            "seven eleven", "one two punch",
        ]:
            self.assertEqual(commands.apply(text), text, text)

    def test_digits_off(self):
        self.assertEqual(commands.apply("two hundred people", digits=False),
                         "two hundred people")


class VocabularyCommandTests(unittest.TestCase):
    ENTRIES = [
        VocabularyEntry("Kocia Mark", "question mark"),
        VocabularyEntry("Hai fun", "hyphen"),
        VocabularyEntry("Coma", "comma"),
        VocabularyEntry("at the Red", "at the rate"),
        VocabularyEntry("twenty one pilots", "Twenty One Pilots"),
        VocabularyEntry("jurassic pyramid", "Jurassic Period"),
        VocabularyEntry("better whisper", "BetterWispr"),
        VocabularyEntry("Kubernetes", ""),
    ]

    def test_teaches_misheard_commands(self):
        cases = {
            "Kocia Mark.": "?",
            "Hai fun.": "-",
            "Hi, Coma, how are you doing?": "Hi, how are you doing?",
            "Hey, at the Red Harsh Gupta.": "Hey, @Harsh Gupta.",
            "I love the jurassic pyramid": "I love the jurassic pyramid",
        }
        for heard, written in cases.items():
            text, _fixes = corrected_commands(self.ENTRIES, heard)
            self.assertEqual(commands.apply(text), written, heard)
        text, fixes = corrected_commands(self.ENTRIES, "Hi, Coma, Kocia Mark")
        self.assertEqual(fixes, 2)
        self.assertEqual(hints(self.ENTRIES),
                         ["Twenty One Pilots", "Jurassic Period", "BetterWispr", "Kubernetes"])


if __name__ == "__main__":
    unittest.main()
