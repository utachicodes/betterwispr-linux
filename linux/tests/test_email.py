"""Ported expectations from CoreTests.swift (emailDictation*) and
DictationFormatTests.swift (EmailDictation request checks)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import email, pipeline


class EmailComposeTests(unittest.TestCase):
    def test_greeting_body_and_sign_off(self):
        cases = {
            "Write an email to Sarah saying I will be on holiday tomorrow. Thanks. Best regards, Cardic.":
                "Hi Sarah,\n\nI will be on holiday tomorrow. Thanks.\n\nBest regards,\nCardic",
            "Draft an email to John that the report is ready, kind regards, cardic.":
                "Hi John,\n\nThe report is ready.\n\nKind regards,\nCardic",
            "write an email to priya patel saying that the deploy is done":
                "Hi Priya Patel,\n\nThe deploy is done.",
            "Write an email to the team, saying lunch is at noon. Cheers, Kartik.":
                "Hi Team,\n\nLunch is at noon.\n\nCheers,\nKartik",
            "Write an email to Sam saying I'm out today. Thanks.":
                "Hi Sam,\n\nI'm out today.\n\nThanks",
            "Write an email to Sam saying thanks.":
                "Hi Sam,\n\nThanks.",
            "Write an email to Sam saying I'm out. Thanks, see you soon.":
                "Hi Sam,\n\nI'm out. Thanks, see you soon.",
            "Write an email to Ancore with this content, we launch on Friday.":
                "Hi Ancore,\n\nWe launch on Friday.",
            "Draft an email to Sam with the following message: the deck is ready. Thanks, Kartik.":
                "Hi Sam,\n\nThe deck is ready.\n\nThanks,\nKartik",
            "Write an email to Sam: I'm running late.":
                "Hi Sam,\n\nI'm running late.",
        }
        for spoken, expected in cases.items():
            self.assertEqual(email.compose(spoken), expected, spoken)

    def test_ordinary_dictation_ignored(self):
        for text in [
            "I will write an email to Sarah saying I'm late.",
            "Write an email to Sarah.",
            "Send the report to Sarah saying it is done.",
            "I live in Delhi.",
        ]:
            self.assertIsNone(email.compose(text), text)

    def test_names_with_digits_or_underscore_are_ignored(self):
        # Upstream's name class is letters (plus '’.-): a digit or
        # underscore glued to the name means no match (verified against
        # EmailDictation.swift). Regression: the Python port's trailing
        # [\w...] accepted "Sam2"/"Sam_2" and emitted "Hi Sam2,".
        for text in [
            "Write an email to Sam2 saying hello",
            "Write an email to Sam_2 saying hello",
        ]:
            self.assertIsNone(email.compose(text), text)
        # Signer side (verified against EmailDictation.swift on 2026-12-14):
        # "Kartik2" cannot be a signer name, so no sign-off split happens,
        # but the email still composes with the body untouched.
        self.assertEqual(
            email.compose("Write an email to Sam saying I'm out. Thanks, Kartik2."),
            "Hi Sam,\n\nI'm out. Thanks, Kartik2.")

    def test_is_request(self):
        for text in [
            "Write an email to Ancore with this content, hello",
            "please draft a quick e-mail to Sam",
            "Can you please write an email to Angkor? The email will be Hey Angkor, thanks.",
            "Hey thank you for the so write an email for me. Thank you for this opportunity.",
            "Can you write this email to Ankor? Hi Ankor, thank you.",
        ]:
            self.assertTrue(email.is_request(text), text)
        for text in [
            "I will write an email to Sam later",
            "Send the report to Sam",
        ]:
            self.assertFalse(email.is_request(text), text)

    def test_after_request(self):
        self.assertEqual(
            email.after_request("Can you please write an email to Angkor? The email will be thanks."),
            " The email will be thanks.")
        self.assertEqual(email.after_request("just some words"), "just some words")


class PipelineEmailTests(unittest.TestCase):
    def test_pipeline_lays_out_email_by_default(self):
        prepared = pipeline.prepare(
            "Write an email to Sam saying thanks.", language="en")
        self.assertEqual(prepared.text, "Hi Sam,\n\nThanks.")

    def test_pipeline_email_can_be_turned_off(self):
        prepared = pipeline.prepare(
            "Write an email to Sam saying thanks.", language="en", email_layout=False)
        self.assertEqual(prepared.text, "Write an email to Sam saying thanks.")

    def test_pipeline_email_not_applied_for_explicit_non_english(self):
        prepared = pipeline.prepare(
            "Write an email to Sam saying thanks.", language="de")
        self.assertEqual(prepared.text, "Write an email to Sam saying thanks.")


if __name__ == "__main__":
    unittest.main()
