"""Ported expectations from CoreTests.swift
(spokenNumbersBecomeDigitsInOtherLanguages)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import pipeline
from betterwispr_linux.localized_numbers import apply


class LocalizedNumberTests(unittest.TestCase):
    def test_digits_in_other_languages(self):
        cases = [
            ("PR número quatro mil quinhentos e sessenta e sete", "pt", "PR número 4567"),
            ("PR número quatro cinco seis sete", None, "PR número 4567"),
            ("Na PR quarenta e quatro noventa e oito.", "pt", "Na PR 4498."),
            ("Aposta o número seis também.", None, "Aposta o número 6 também."),
            ("depois merja quatro mil quatrocentos setenta e nove", "pt", "depois merja 4479"),
            ("quatro mil oitocentos novecentos e oito", "pt", "4800 908"),
            ("Cinco oito onze foi merjada.", "pt", "5811 foi merjada."),
            ("Eu tenho dois gatos e três cachorros", "pt", "Eu tenho 2 gatos e 3 cachorros"),
            ("dois e três", "pt", "2 e 3"),
            ("um milhão de reais", "pt", "1 milhão de reais"),
            ("PR número um", "pt", "PR número 1"),
            ("Na PR quarenta e quatro mil novecentos e oito.", "pt", "Na PR 44908."),
            ("dois ponto cinco", "pt", "2.5"),
            ("Subiu três vírgula cinco por cento.", "pt", "Subiu 3,5%."),
            ("versão zero ponto um ponto seis", "pt", "versão 0.1.6"),
            ("mil duzentos ponto trinta e quatro", "pt", "1200.34"),
            ("ponto de vista", "pt", "ponto de vista"),
            ("tengo dos gatos y tres perros", "es", "tengo 2 gatos y 3 perros"),
            ("j'ai deux chats et trois chiens", "fr", "j'ai 2 chats et 3 chiens"),
            ("ich habe zwei Katzen", "de", "ich habe 2 Katzen"),
            ("O orçamento é duzentos e cinquenta mil reais.", "pt", "O orçamento é 250000 reais."),
            ("Esperei dez minutos", "pt", "Esperei 10 minutos"),
            ("mil e quinhentos", "pt", "1500"),
            ("Em dois mil e vinte e seis,", "pt", "Em 2026,"),
            ("cento e vinte", "pt", "120"),
            ("duzentas e quatorze pessoas", "pt", "214 pessoas"),
            ("cinco milhões", "pt", "5 milhões"),
            ("Cresceu dez por cento.", "pt", "Cresceu 10%."),
            ("vinte e cinco, trinta", "pt", "25, 30"),
            ("PR número cuatro mil quinientos sesenta y siete", "es", "PR número 4567"),
            ("doscientos cincuenta mil euros", "es", "250000 euros"),
            ("le ticket numéro quatre cinq six sept", "fr", "le ticket numéro 4567"),
            ("quatre mille cinq cent soixante-sept", "fr", "4567"),
            ("PR Nummer viertausendfünfhundertsiebenundsechzig", "de", "PR Nummer 4567"),
            ("il numero quattromilacinquecentosessantasette", "it", "il numero 4567"),
            ("четыре тысячи пятьсот шестьдесят семь", "ru", "4567"),
            ("dwa tysiące dwadzieścia sześć", "pl", "2026"),
            ("o ticket número dois três", "pt", "o ticket número 23"),
            ("em mil novecentos e noventa e nove", "pt", "em 1999"),
        ]
        for spoken, language, expected in cases:
            self.assertEqual(apply(spoken, language), expected, f"{spoken!r} ({language})")

    def test_unchanged(self):
        cases = [
            ("uma coisa", "pt"), ("Ele é um dos melhores", "pt"), ("Mil desculpas", "pt"),
            ("PR5809", "pt"), ("a PR tem cheques", "pt"),
            ("una vez", "es"), ("un jour", "fr"), ("espera um segundo", "pt"),
            ("vou para o quarto", "pt"), ("un segundo por favor", "es"),
            ("die zweite Version", "de"), ("le dixième étage", "fr"),
            ("secondo me è giusto", "it"), ("die Entwicklung", "de"),
            ("twenty five people", "en"), ("I have twenty five people here today", None),
            ("un chat et une souris", "fr"), ("il y a un problème", "fr"),
            ("uno de ellos", "es"), ("una vez más", "es"), ("um dia desses", "pt"),
            ("ein Hund und eine Katze", "de"), ("uno dei migliori", "it"),
            ("un giorno", "it"), ("son las dos treinta", "es"),
            ("às onze trinta", "pt"), ("deux trois jours", "fr"), ("o primeiro lugar", "pt"),
        ]
        for text, language in cases:
            self.assertEqual(apply(text, language), text, f"{text!r} ({language})")

    def test_compound_words(self):
        self.assertEqual(apply("siebenundsechzig", "de"), "67")
        self.assertEqual(apply("sessantasette", "it"), "67")
        self.assertEqual(apply("quatre-vingt-dix-neuf", "fr"), "99")
        # Ordinals must not segment into numbers.
        self.assertEqual(apply("die zweite Version", "de"), "die zweite Version")

    def test_english_is_skipped_even_when_detected_words_overlap(self):
        self.assertEqual(apply("twenty five people", "en"), "twenty five people")
        self.assertEqual(apply("twenty five people", "auto"), "twenty five people")


class PipelineLocalizedTests(unittest.TestCase):
    def test_pipeline_applies_localized_numbers_for_explicit_language(self):
        prepared = pipeline.prepare(
            "Eu tenho dois gatos", language="pt")
        self.assertEqual(prepared.text, "Eu tenho 2 gatos")

    def test_pipeline_digits_off_keeps_words(self):
        prepared = pipeline.prepare(
            "Eu tenho dois gatos", language="pt", digits=False)
        self.assertEqual(prepared.text, "Eu tenho dois gatos")

    def test_pipeline_auto_detects_portuguese_numbers(self):
        prepared = pipeline.prepare(
            "PR número quatro cinco seis sete", language=None)
        self.assertEqual(prepared.text, "PR número 4567")


class AdversarialRegressionTests(unittest.TestCase):
    """Tester pass repros: expectations are upstream (ICU-spelled) behavior.
    Several FAIL on current lexicons — fix production, not these tests."""

    def test_french_70_to_99_forms(self):
        cases = [
            ("soixante-et-onze", "71"), ("soixante et onze", "71"),
            ("soixante-douze", "72"), ("soixante-treize", "73"),
            ("soixante-quatorze", "74"), ("soixante-quinze", "75"),
            ("soixante-seize", "76"),
            ("quatre-vingt-un", "81"), ("quatre-vingt-deux", "82"),
            ("quatre-vingt-neuf", "89"),
        ]
        for spoken, expected in cases:
            self.assertEqual(apply(spoken, "fr"), expected, spoken)

    def test_french_standalone_and_plural_hundreds(self):
        self.assertEqual(apply("cent euros", "fr"), "100 euros")
        self.assertEqual(apply("deux cents euros", "fr"), "200 euros")
        self.assertEqual(apply("cent un", "fr"), "101")
        self.assertEqual(apply("cent cinquante", "fr"), "150")
        self.assertEqual(apply("deux cents cinquante", "fr"), "250")

    def test_italian_fused_forms(self):
        cases = [("ventuno", "21"), ("ventotto", "28"), ("ottantotto", "88"),
                 ("cento", "100"), ("centouno", "101"), ("cento uno", "101")]
        for spoken, expected in cases:
            self.assertEqual(apply(spoken, "it"), expected, spoken)

    def test_gendered_and_apocopated_forms(self):
        self.assertEqual(apply("trezentas pessoas", "pt"), "300 pessoas")
        self.assertEqual(apply("doscientas personas", "es"), "200 personas")
        self.assertEqual(apply("un millón", "es"), "1 millón")
        self.assertEqual(apply("eine Million", "de"), "1 Million")

    def test_ordinary_words_stay_unchanged(self):
        for word, lang in [("settembre", "it"), ("ottobre", "it"),
                           ("dicembre", "it"), ("Stein", "de"), ("Bein", "de"),
                           ("sechste", "de"), ("erstens", "de")]:
            self.assertEqual(apply(word, lang), word, word)
        self.assertEqual(apply("once upon a time", None), "once upon a time")
        self.assertEqual(apply("il numero sei", None), "il numero 6")


if __name__ == "__main__":
    unittest.main()
