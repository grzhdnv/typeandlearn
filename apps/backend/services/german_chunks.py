"""German source groups over a pinned dependency parser; no provider calls."""
from collections import Counter
import threading
import re
from services.hint_validation import word_key
from importlib.metadata import version
from functools import lru_cache

RULE_VERSION = "de-alignment-v3"

# Both alignment and grammar use this parser. Keep it separate from the
# preprocessing pipeline, which has different tokenization and sentence rules.
_parser_lock = threading.Lock()


@lru_cache(maxsize=1)
def _parser():
    import spacy

    return spacy.load("de_core_news_sm", exclude=["ner"])


class GermanChunker:
    def __init__(self):
        self.version = RULE_VERSION + ":" + version("de-core-news-sm")

    def parse(self, source: str) -> dict:
        with _parser_lock:
            return chunk_sentence(_parser(), source)

    def grammar_evidence(self, source: str) -> dict:
        spans = [(m.start(), m.end()) for m in re.finditer(r"\S+", source) if word_key(m.group())]
        with _parser_lock:
            doc = _parser()(source)
            def ids(token):
                return [i for i, (a, b) in enumerate(spans) if a < token.idx + len(token) and token.idx < b]
            return {"status": "predicted", "model": self.version,
                "tokens": [{"source_indices": ids(t), "text": t.text, "lemma": t.lemma_,
                    "pos": t.pos_, "morphology": t.morph.to_dict(), "dependency": t.dep_,
                    "head_source_indices": ids(t.head)} for t in doc if not t.is_punct and not t.is_space]}


def chunk_sentence(nlp, source: str) -> dict:
    """Fixed grammar rules over a pinned statistical parse; exact token partition."""
    if any(ord(c) > 0xFFFF for c in source):
        raise ValueError("Pilot accepts BMP text only; astral alignment offsets need a separate contract test")
    doc = nlp(source)
    words = [t for t in doc if not t.is_punct and not t.is_space]
    parent = {t.i: t.i for t in words}
    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    def merge(ids):
        ids = [i for i in ids if i in parent]
        if ids:
            head = min(root(i) for i in ids)
            for i in ids:
                parent[root(i)] = head
    noun_chunks = list(doc.noun_chunks)
    for phrase in noun_chunks:
        merge([t.i for t in phrase])
    # Bind prepositions to their noun objects, without swallowing whole subtrees.
    joint_units = []
    for token in words:
        if token.pos_ == "ADP" and token.dep_ != "svp":
            for phrase in noun_chunks:
                if phrase.root.head.i == token.i:
                    merge([token.i, *[t.i for t in phrase]])
        # Modal + infinitive and complex prepositions are single meaningful units.
        if token.dep_ == "oc" and token.head.lemma_ in {"können", "müssen", "sollen", "dürfen", "wollen", "mögen"}:
            merge([token.i, token.head.i])
        if token.lemma_ == "rund" and token.head.pos_ == "ADP" and token.head.lemma_ == "um":
            merge([token.i, token.head.i])
        if token.dep_ in {"svp", "compound:prt"}:
            merge([token.i, token.head.i])
            joint_units.append({token.i, token.head.i})
        if token.dep_ in {"aux", "aux:pass"} or (token.dep_ == "oc" and token.head.pos_ == "AUX"):
            merge([token.i, token.head.i])
    # Two explicit idiom entries for this bounded prototype; not a general idiom lexicon.
    idiom_units = []
    for verb in words:
        idiom = {"stecken": ("in", "Krise"), "stehen": ("auf", "Schlauch")}.get(verb.lemma_)
        if idiom:
            prep, noun = idiom
            for phrase in noun_chunks:
                head = phrase.root.head
                if phrase.root.lemma_ == noun and head.lemma_ == prep and head.head.i == verb.i:
                    ids = [verb.i, head.i, *[t.i for t in phrase]]
                    merge(ids)
                    idiom_units.append(set(ids))
    groups = {}
    for token in words:
        groups.setdefault(root(token.i), []).append(token.i)
    chunks = []
    for ids in sorted(groups.values(), key=min):
        chunks.append({"kind": "idiom" if any(unit <= set(ids) for unit in idiom_units) else "group",
                       "joint_units": [sorted(unit) for unit in joint_units if unit <= set(ids)],
                       "token_ids": ids, "text": " ".join(doc[i].text for i in ids),
                       "display": " … ".join(" ".join(doc[i].text for i in run) for run in contiguous(ids)),
                       "source_ranges": [[doc[i].idx, doc[i].idx + len(doc[i])] for i in ids]})
    assert Counter(i for g in chunks for i in g["token_ids"]) == Counter(t.i for t in words)
    return {"source": source, "chunks": chunks,
            "parse": [{"id": t.i, "text": t.text, "lemma": t.lemma_, "pos": t.pos_, "dep": t.dep_, "head": t.head.i} for t in doc]}


def contiguous(ids):
    runs = []
    for i in ids:
        if not runs or i != runs[-1][-1] + 1:
            runs.append([])
        runs[-1].append(i)
    return runs
