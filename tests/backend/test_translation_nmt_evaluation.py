"""Offline safety and contract checks for the bounded translation comparison."""
import asyncio
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/evaluate_translation_nmt.py'
spec = importlib.util.spec_from_file_location('nmt_eval', SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class TranslationNmtEvaluationTests(unittest.TestCase):
    def test_frozen_source_has_eight_segments_and_expected_budget(self):
        packet = module.prepare(SCRIPT.parents[1] / 'tests/fixtures/concert/das-veilchen.txt')
        self.assertEqual(len(packet['cases']), 8)
        self.assertTrue(packet['cases'][0]['source'].endswith(';'))
        self.assertIn('ein’', packet['cases'][2]['source'])
        self.assertIn('Das arme Veilchen', packet['cases'][-1]['source'])
        self.assertLess(packet['nmt_characters_per_provider'], module.LIMIT_CHARACTERS)

    def test_both_providers_explicit_language_and_no_key_in_url(self):
        async def check():
            def handle(request):
                self.assertNotIn('sentinel-secret', str(request.url))
                if 'google' in request.url.host:
                    self.assertEqual(request.headers['X-goog-api-key'], 'sentinel-secret')
                    import json
                    body = json.loads(request.content)
                    self.assertEqual((body['source'],body['target'],body['model']), ('de','en','nmt'))
                    return httpx.Response(200, json={'data':{'translations':[{'translatedText':'A &amp; B'}]}})
                self.assertEqual(request.url.params['from'], 'de')
                self.assertEqual(request.url.params['to'], 'en')
                return httpx.Response(200, json=[{'translations':[{'text':'A & B'}]}])
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                for provider in ('azure','google'):
                    result = await module.nmt(provider, ['a'], client)
                    self.assertEqual(result['translations'], ['A & B'])
        with patch.dict(module.os.environ, {'AZURE_TRANSLATOR_KEY':'sentinel-secret', 'AZURE_TRANSLATOR_REGION':'eastus', 'AZURE_TRANSLATOR_ENDPOINT':'https://api.cognitive.microsofttranslator.com', 'GOOGLE_TRANSLATE_API_KEY':'sentinel-secret'}):
            asyncio.run(check())

    def test_http_error_omits_response_body(self):
        async def check():
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(403, json={'error':'sentinel-secret'}))) as client:
                result = await module.nmt('google', ['a'], client)
                self.assertEqual(result, {'status':'http_error','status_code':403})
        with patch.dict(module.os.environ, {'GOOGLE_TRANSLATE_API_KEY':'sentinel-secret'}):
            asyncio.run(check())

    def test_changed_source_fails_before_network(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/'source.txt'
            source.write_text('changed poem')
            with self.assertRaises(ValueError):
                module.prepare(source)
