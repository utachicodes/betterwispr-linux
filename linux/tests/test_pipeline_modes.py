import unittest

from betterwispr_linux import chinese, formatter, modes, pipeline, polisher, styles


class StyleTests(unittest.TestCase):
    def test_personal_tones_match_upstream_samples(self):
        spoken = "Hey, are you free for lunch tomorrow? Let's do 12 if that works for you."
        self.assertEqual(styles.apply("formal", spoken), spoken)
        self.assertEqual(
            styles.apply("casual", spoken),
            "Hey are you free for lunch tomorrow? Let's do 12 if that works for you",
        )
        self.assertEqual(
            styles.apply("veryCasual", spoken),
            "hey are you free for lunch tomorrow? let's do 12 if that works for you",
        )

    def test_work_and_email_tones(self):
        work = "Hey, if you're free, let's chat about the great results."
        self.assertEqual(
            styles.apply("casual", work),
            "Hey if you're free let's chat about the great results",
        )
        self.assertEqual(
            styles.apply("excited", work),
            "Hey, if you're free, let's chat about the great results!",
        )
        email = "Hi Alex,\n\nIt was great talking with you today. Looking forward to our next chat.\n\nBest,\nMary"
        self.assertEqual(
            styles.apply("casual", email),
            "Hi Alex, it was great talking with you today. Looking forward to our next chat.\n\nBest,\nMary",
        )

    def test_tones_keep_numbers_names_and_ellipses(self):
        self.assertEqual(styles.apply("casual", "It costs 1,200 dollars, sadly."), "It costs 1,200 dollars sadly")
        self.assertEqual(
            styles.apply("veryCasual", "I met iPhone fans. NASA called. Kartik said hi"),
            "i met iPhone fans. NASA called. kartik said hi",
        )
        self.assertEqual(styles.apply("excited", "Wait for it..."), "Wait for it...")
        self.assertEqual(styles.apply("excited", "Is it done?"), "Is it done?")
        self.assertEqual(styles.apply("casual", "See you at 5 p.m."), "See you at 5 p.m.")
        self.assertEqual(styles.apply("casual", "Hi team,\n\nI shipped it."), "Hi team, I shipped it")
        self.assertEqual(styles.apply("bogus-tone", "Hello."), "Hello.")


class ChineseTests(unittest.TestCase):
    def test_simplified_to_traditional(self):
        self.assertEqual(chinese.convert("学习汉语很难", "traditional", "zh"), "學習漢語很難")
        self.assertEqual(chinese.convert("我们去学校", "traditional", "zh-Hans"), "我們去學校")

    def test_traditional_to_simplified(self):
        self.assertEqual(chinese.convert("學習漢語很難", "simplified", "zh-Hant"), "学习汉语很难")
        self.assertEqual(chinese.convert("頭髮", "simplified", "zh"), "头发")

    def test_non_chinese_language_unchanged(self):
        self.assertEqual(chinese.convert("学习汉语", "traditional", "en"), "学习汉语")
        self.assertEqual(chinese.convert("hello world", "traditional", None), "hello world")
        self.assertEqual(chinese.convert("学习汉语", "traditional", None), "學習漢語")

    def test_off_script_unchanged(self):
        self.assertEqual(chinese.convert("学习汉语", "", "zh"), "学习汉语")
        self.assertEqual(chinese.convert("学习汉语", None, "zh"), "学习汉语")


class ModeMatchingTests(unittest.TestCase):
    def test_trigger_word_stripped_from_either_end(self):
        mode = modes.WritingMode(trigger_words=["email"])
        def stripped(text):
            hit = modes.match_modes([mode], transcript=text)
            return hit.transcript if hit else None

        self.assertEqual(stripped("Email, hi John, the deck is ready."), "Hi John, the deck is ready.")
        self.assertEqual(stripped("EMAIL hi John"), "Hi John")
        self.assertEqual(stripped("hi John, the deck is ready. Email."), "hi John, the deck is ready.")
        self.assertEqual(stripped("is the deck ready, email?"), "is the deck ready?")
        self.assertEqual(stripped("Email, the deck is ready, email."), "The deck is ready.")
        self.assertEqual(stripped("Email."), "")
        self.assertIsNone(stripped("Emailing the team now."))
        self.assertIsNone(stripped("Check the gmail."))

    def test_tier_preference_trigger_then_website_then_app(self):
        app = modes.WritingMode(name="Notes", apps=["com.apple.Notes"])
        site = modes.WritingMode(name="GitHub", websites=["github.com"])
        spoken = modes.WritingMode(name="Casual", trigger_words=["casual"])
        modes_list = [app, site, spoken]
        hit = modes.match_modes(modes_list, transcript="Casual, see you soon.", url="https://github.com/pulls", app_id="com.apple.Notes")
        self.assertEqual(hit.mode.name, "Casual")
        self.assertEqual(hit.transcript, "See you soon.")
        hit = modes.match_modes(modes_list, transcript="See you soon.", url="https://github.com/pulls", app_id="com.apple.Notes")
        self.assertEqual(hit.mode.name, "GitHub")
        hit = modes.match_modes(modes_list, url="https://example.com", app_id="com.apple.Notes")
        self.assertEqual(hit.mode.name, "Notes")
        self.assertIsNone(modes.match_modes(modes_list))

    def test_disabled_modes_never_match(self):
        off = modes.WritingMode(name="Off", is_enabled=False, websites=["github.com"], trigger_words=["note"])
        self.assertIsNone(modes.match_modes([off], transcript="Note buy milk", url="https://github.com"))
        self.assertFalse(modes.needs_website([off]))

    def test_resolve_inherits_unset_fields(self):
        mode = modes.WritingMode(cleanup="none", tone="casual", instructions="be brief")
        self.assertEqual(modes.resolve(mode, "light", "formal"), ("none", "casual", "be brief"))
        self.assertEqual(modes.resolve(None, "light", "formal"), ("light", "formal", ""))

    def test_from_dict_tolerates_unknown_values(self):
        mode = modes.WritingMode.from_dict({"cleanup": "extreme", "tone": "loud", "name": "X"})
        self.assertIsNone(mode.cleanup)
        self.assertIsNone(mode.tone)
        self.assertEqual(mode.name, "X")
        round_trip = modes.WritingMode.from_dict(mode.to_dict())
        self.assertEqual(round_trip.name, "X")


class FormatterTests(unittest.TestCase):
    def test_explicit_order_detection(self):
        self.assertTrue(formatter.has_explicit_order("First buy milk, second buy bread, third buy eggs."))
        self.assertFalse(formatter.has_explicit_order("The first room is small and the second room is big."))

    def test_layout_explicit_order_renders_numbered_list(self):
        text = "For the trip, first buy the tickets, second pack the bags, and third book the hotel."
        out = formatter.layout_explicit_order(text)
        self.assertIn("For the trip", out)
        self.assertIn("1. Buy the tickets.", out)
        self.assertIn("2. Pack the bags.", out)
        self.assertIn("3. Book the hotel.", out)

    def test_render_rejects_invented_items(self):
        text = "We should rotate the logs, update the backups and email Priya."
        out = formatter.render_list_layout(text, "bullets", ["rotate the logs", "invented flying cars", "email Priya"])
        self.assertEqual(out, text)

    def test_render_bullets_from_model_items(self):
        text = "We should rotate the logs, update the backups and email Priya."
        out = formatter.render_list_layout(text, "bullets", ["rotate the logs", "update the backups", "email Priya"])
        self.assertIn("We should:", out)
        self.assertIn("- Rotate the logs.", out)
        self.assertIn("- Email Priya.", out)


class PolisherTests(unittest.TestCase):
    def test_minimum_words_gate(self):
        calls = []
        def transport(system, user, timeout):
            calls.append(user)
            return "edited text here now"
        self.assertIsNone(polisher.polish("too short", transport))
        self.assertEqual(calls, [])

    def test_accepts_a_bounded_edit(self):
        def transport(system, user, timeout):
            self.assertIn("<TRANSCRIPT>", user)
            return "Tell the team we will meet on Friday morning."
        out = polisher.polish("Tell the team we will meet on Thursday. Actually, wait, Friday morning works better.", transport)
        self.assertEqual(out, "Tell the team we will meet on Friday morning.")

    def test_rejects_invented_vocab_and_length_blowups(self):
        def transport(system, user, timeout):
            return "Completely unrelated words about quantum zebra bananas sailing moonlight"
        self.assertIsNone(polisher.polish("Tell the team we will meet on Thursday morning please", transport))

    def test_failure_keeps_light_text_via_none(self):
        def transport(system, user, timeout):
            raise polisher.PolishError("endpoint down")
        self.assertIsNone(polisher.polish("Tell the team we will meet on Thursday morning please", transport))

    def test_transient_failure_retries_then_succeeds(self):
        attempts = {"n": 0}
        def transport(system, user, timeout):
            attempts["n"] += 1
            if attempts["n"] < 2:
                raise polisher.TransientPolishError("429")
            return "Tell the team we will meet on Thursday morning please."
        out = polisher.polish("Tell the team we will meet on Thursday morning please", transport)
        self.assertEqual(out, "Tell the team we will meet on Thursday morning please.")
        self.assertEqual(attempts["n"], 2)

    def test_format_rules_reach_the_prompt(self):
        seen = {}
        def transport(system, user, timeout):
            seen["system"] = system
            return "Hi Sam,\n\nThe launch moved to Friday. Please send me the deck by Thursday."
        out = polisher.polish(
            "Write an email to Sam saying the launch moved to Friday and please send me the deck by Thursday",
            transport, format_rules=pipeline.FORMAT_RULES["email"],
        )
        self.assertIn("Write an email body", seen["system"])
        self.assertEqual(out, "Hi Sam,\n\nThe launch moved to Friday. Please send me the deck by Thursday.")


class PipelineIntegrationTests(unittest.TestCase):
    def test_mode_trigger_strips_and_applies_tone(self):
        mode = modes.WritingMode(name="Casual", trigger_words=["casual"], tone="casual")
        out = pipeline.prepare("Casual, hey there, are you free tomorrow morning?", cleanup="light", modes=[mode])
        self.assertEqual(out.text, "Hey there are you free tomorrow morning?")

    def test_chinese_conversion_before_cleanup(self):
        out = pipeline.prepare("学习汉语很难", language="zh", chinese_script="traditional", cleanup="none")
        self.assertEqual(out.text, "學習漢語很難")

    def test_medium_polish_applies_then_tone(self):
        def transport(system, user, timeout):
            return "Tell the team we will meet on Friday morning."
        out = pipeline.prepare(
            "Tell the team we will meet on Thursday. Actually, wait, Friday morning works better.",
            cleanup="medium", polish_transport=transport,
        )
        self.assertEqual(out.text, "Tell the team we will meet on Friday morning.")

    def test_medium_without_transport_keeps_light_text(self):
        out = pipeline.prepare(
            "Tell the team we will meet on Thursday morning please.",
            cleanup="medium", polish_transport=None,
        )
        self.assertEqual(out.text, "Tell the team we will meet on Thursday morning please.")

    def test_style_applies_without_polish(self):
        out = pipeline.prepare(
            "Hey, are you free for lunch tomorrow?",
            cleanup="light", tones={"other": "casual"},
        )
        self.assertEqual(out.text, "Hey are you free for lunch tomorrow?")

    def test_explicit_order_is_laid_out_as_numbered_list(self):
        out = pipeline.prepare("First buy milk, second buy bread, third buy eggs.", cleanup="light")
        self.assertIn("1. Buy milk.", out.text)
        self.assertIn("2. Buy bread.", out.text)
        self.assertIn("3. Buy eggs.", out.text)


if __name__ == "__main__":
    unittest.main()
