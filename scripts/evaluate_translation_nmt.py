"""Opt-in bounded NMT comparison; never writes personal texts or changes routing."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

import httpx
from sqlmodel import Session, select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'apps/backend'))
sys.path.insert(0, str(ROOT / 'scripts'))

# Project imports require the repository-local backend and script paths above.
from core.settings import Settings  # noqa: E402
from core.database import engine  # noqa: E402
from models.providers import ProviderCallRecord  # noqa: E402
from services.llm_service import LlmService  # noqa: E402
from services.preprocessing_service import PreprocessingService  # noqa: E402
from services.provider_governor import ProviderGovernor, ProviderBudgetExceeded  # noqa: E402
from evaluate_providers import preflight_openrouter  # noqa: E402

SOURCE_HASH = 'e14e1e1aa5618c23963ead234583edcb48f8fa8af0673b35f343e642e3003d3f'
OWNER = 'translation-nmt-2026-10-25'
LIMIT_CALLS = 64
LIMIT_TOKENS = 160_000
LIMIT_CHARACTERS = 3000  # per NMT provider, including full-text condition


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def prepare(source):
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_HASH:
        raise ValueError('Source differs from the frozen concert fixture')
    title, body = raw.decode().split('\n\n', 1)
    paragraphs, _ = PreprocessingService().process_text(body, 'German')
    sentences = [s['text'] for p in paragraphs for s in p['sentences']]
    return {'source_sha256': SOURCE_HASH, 'title': title.splitlines()[0], 'body': body,
            'cases': [{'id': f'V{i+1:02}', 'source': s} for i, s in enumerate(sentences)],
            'nmt_characters_per_provider': len(body) + sum(map(len, sentences)),
            'context_policy': 'NMT segmented items are independent; full text is a separate condition. LLM baseline receives the complete body as context.'}


class Guard(ProviderGovernor):
    def reserve(self, provider, model, owner, task, input_bound, token_estimate, max_output):
        with Session(self.engine) as session:
            rows = session.exec(select(ProviderCallRecord).where(ProviderCallRecord.owner_id == OWNER)).all()
        if provider == 'deepseek' or len(rows) >= LIMIT_CALLS or sum(r.tokens for r in rows) + max(input_bound, token_estimate) + max_output > LIMIT_TOKENS:
            raise ProviderBudgetExceeded('Frozen evaluation ceiling', code='evaluation_budget')
        return super().reserve(provider, model, owner, task, input_bound, token_estimate, max_output)


async def nmt(provider, texts, client):
    if provider == 'azure':
        key = os.environ['AZURE_TRANSLATOR_KEY']
        endpoint = os.environ.get('AZURE_TRANSLATOR_ENDPOINT', 'https://api.cognitive.microsofttranslator.com').rstrip('/')
        if not endpoint.startswith('https://') or not endpoint.endswith('.microsofttranslator.com'):
            raise ValueError('Unsupported Azure endpoint; inspect without logging its key')
        response = await client.post(endpoint + '/translate', params={'api-version':'3.0', 'from':'de', 'to':'en', 'textType':'plain'},
            headers={'Ocp-Apim-Subscription-Key':key, 'Ocp-Apim-Subscription-Region':os.environ['AZURE_TRANSLATOR_REGION']},
            json=[{'Text': t} for t in texts])
    else:
        response = await client.post('https://translation.googleapis.com/language/translate/v2',
            headers={'X-goog-api-key':os.environ['GOOGLE_TRANSLATE_API_KEY']},
            json={'q':texts, 'source':'de', 'target':'en', 'format':'text', 'model':'nmt'})
    # Never raise HTTPStatusError: its URL might carry credentials on a future adapter.
    if response.status_code != 200:
        return {'status':'http_error', 'status_code':response.status_code}
    data = response.json()
    values = [r['translations'][0]['text'] for r in data] if provider == 'azure' else [html.unescape(r['translatedText']) for r in data['data']['translations']]
    if len(values) != len(texts) or not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError('Incomplete NMT result')
    return {'status':'complete', 'status_code':200, 'translations':values}


async def run(args):
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    packet = prepare(args.source)
    path = output / 'source.json'
    if path.exists() and json.loads(path.read_text()) != packet:
        raise ValueError('Refusing to change an existing frozen packet')
    save(path, packet)
    if packet['nmt_characters_per_provider'] > LIMIT_CHARACTERS:
        raise ValueError('Source exceeds NMT character ceiling')
    if not args.live:
        print(f"Prepared {len(packet['cases'])} segments; {packet['nmt_characters_per_provider']} characters/provider", flush=True)
        return
    if not args.billing_confirmed:
        raise ValueError('Confirm actual resource billing/quota settings before live calls')
    # An invocation is single-writer; retain uncertain reservations across restarts.
    lock = output / '.running'
    with lock.open('x') as handle:
        handle.write(str(os.getpid()))
    rows_path = output / 'results.json'
    rows = json.loads(rows_path.read_text()) if rows_path.exists() else []
    try:
        async with httpx.AsyncClient(timeout=45, follow_redirects=False) as client:
            for provider in ('azure', 'google'):
                for condition, texts in (('segments', [c['source'] for c in packet['cases']]), ('full-text', [packet['body']])):
                    if any(r['provider'] == provider and r['condition'] == condition for r in rows):
                        continue
                    # Persist before dispatch; errors/timeouts consume the reserved source chars.
                    reserved = sum(r.get('source_characters', 0) for r in rows if r['provider'] == provider)
                    chars = sum(map(len, texts))
                    if reserved + chars > LIMIT_CHARACTERS:
                        raise ValueError('Persistent NMT character ceiling reached')
                    row = {'id':uuid4().hex, 'provider':provider, 'condition':condition, 'status':'unknown', 'source_characters':chars, 'started_at':time.time()}
                    rows.append(row)
                    save(rows_path, rows)
                    started = time.monotonic()
                    try:
                        row.update(await nmt(provider, texts, client))
                    except Exception as exc:
                        row['error_type'] = type(exc).__name__
                    row['seconds'] = round(time.monotonic()-started, 3)
                    save(rows_path, rows)
                    print(provider, condition, row['status'], row['seconds'], flush=True)
                    if row['status'] != 'complete':
                        raise RuntimeError('NMT attempt incomplete; no automatic retry')
        if args.baseline:
            cfg = Settings()
            free = [m for m in cfg.fallback_models if m.startswith('openrouter:') and m.endswith(':free')]
            await preflight_openrouter(free, output / 'free-models.json', cfg, minimum_requests=0)
            svc = LlmService(str(cfg.translation_prompt_file), str(cfg.practice_prompt_file), cfg.model_name, cfg.structured_model_name, free, governor=Guard(engine, cfg))
            save(output / 'prompts.json', svc._prompts)
            save(output / 'baseline-config.json', {'model':cfg.model_name, 'structured_model':cfg.structured_model_name, 'fallbacks':free, 'prompt_version':cfg.prompt_version, 'max_output':cfg.llm_max_output_tokens, 'annotation_max_output':cfg.llm_annotation_max_output_tokens, 'paid_fallback':False})
            try:
                for case in packet['cases']:
                    if any(r['provider'] == 'current-pipeline' and r['condition'] == case['id'] for r in rows):
                        continue
                    row = {'provider':'current-pipeline', 'condition':case['id'], 'status':'unknown', 'started_at':time.time()}
                    rows.append(row)
                    save(rows_path, rows)
                    started = time.monotonic()
                    print('START baseline', case['id'], flush=True)
                    try:
                        result = await asyncio.wait_for(svc.translate_sentence_async(packet['title'], packet['body'], case['source'], owner_id=OWNER, source_language='German'), timeout=180)
                        row.update(status='complete', output=result.model_dump(exclude={'usage'}))
                    except Exception as exc:
                        row.update(status='unavailable', error_type=type(exc).__name__)
                    row['seconds'] = round(time.monotonic()-started, 3)
                    save(rows_path, rows)
                    print('DONE baseline', case['id'], row['status'], row['seconds'], flush=True)
            finally:
                await svc.aclose()
            with Session(engine) as session:
                calls = session.exec(select(ProviderCallRecord).where(ProviderCallRecord.owner_id == OWNER)).all()
                save(output / 'accounting.json', {'calls':[{'id':c.id, 'provider':c.provider, 'model':c.model, 'status':c.status, 'tokens':c.tokens, 'cost_microusd':c.cost_microusd} for c in calls], 'note':'Unknown reservations retained; NMT uses the separate character reservations in results.json.'})
    finally:
        lock.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--billing-confirmed', action='store_true')
    parser.add_argument('--baseline', action='store_true')
    asyncio.run(run(parser.parse_args()))
