"""Missing language entries are normal; outages and malformed responses are retryable."""
import unittest
from unittest import mock

import requests

from services.dictionary_service import DictionaryService, DictionaryLookupUnavailable


def response(status, data):
    value = mock.Mock(status_code=status)
    value.json.return_value = data
    if status >= 400:
        value.raise_for_status.side_effect = requests.HTTPError("Synthetic status")
    return value


class DictionaryServiceTests(unittest.TestCase):
    def test_page_without_german_entry_is_not_a_service_failure(self):
        with mock.patch("services.dictionary_service.requests.get", side_effect=[
            response(200, {"en": [{"partOfSpeech": "Proper noun", "definitions": [{"definition": "A surname"}]}]}), response(404, {})]) as get:
            self.assertIsNone(DictionaryService().translate_word("Emde", "German"))
        self.assertEqual(get.call_count, 2)
        self.assertTrue(get.call_args_list[0].args[0].endswith("/Emde"))
        self.assertTrue(get.call_args_list[1].args[0].endswith("/emde"))

    def test_matching_entry_keeps_clean_definition_and_does_not_fetch_variants(self):
        with mock.patch("services.dictionary_service.requests.get", return_value=response(200, {"de": [
            {"partOfSpeech": "Noun", "definitions": [{"definition": "a <b>dog</b>"}]}]})) as get:
            self.assertEqual(DictionaryService().translate_word("Hund", "German"), "[Noun]\n  1. a dog")
        get.assert_called_once()

    def test_empty_definition_headers_do_not_count_as_found_definitions(self):
        with mock.patch("services.dictionary_service.requests.get", return_value=response(200, {"de": [
            {"partOfSpeech": "Noun", "definitions": [{"definition": "<i></i>"}]}]})):
            self.assertIsNone(DictionaryService().translate_word("Name", "German"))

    def test_transport_and_http_failures_do_not_turn_into_missing_entries(self):
        for error in [requests.Timeout("private request detail"), requests.ConnectionError("connection unavailable")]:
            with self.subTest(error=type(error).__name__), mock.patch("services.dictionary_service.requests.get", side_effect=error) as get:
                with self.assertRaises(DictionaryLookupUnavailable):
                    DictionaryService().translate_word("Hund", "German")
                get.assert_called_once()
        for status in [403, 429, 500, 503]:
            with self.subTest(status=status), mock.patch("services.dictionary_service.requests.get", return_value=response(status, {})) as get:
                with self.assertRaises(DictionaryLookupUnavailable):
                    DictionaryService().translate_word("Hund", "German")
                get.assert_called_once()

    def test_invalid_payload_is_a_service_failure(self):
        with mock.patch("services.dictionary_service.requests.get", return_value=response(200, ["invalid"])):
            with self.assertRaises(DictionaryLookupUnavailable):
                DictionaryService().translate_word("Hund", "German")
