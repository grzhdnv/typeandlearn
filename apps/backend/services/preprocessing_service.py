"""Service for processing raw text into sentences and extracting word frequencies."""

from collections import Counter, OrderedDict
import gc
import threading
from typing import Any, Dict, List, Tuple, cast
import unicodedata

from services.text_sanitizer import TextSanitizer
from services.vocabulary_tokens import vocabulary_tokens


class MissingLanguageModelError(RuntimeError):
    """A required local spaCy pipeline is not installed."""


class PreprocessingService:
    """Preprocess raw text using spaCy."""

    def __init__(self) -> None:
        self._models: OrderedDict[str, Any] = OrderedDict()
        self._model_lock = threading.Lock()

    def _get_nlp(self, language: str):
        lang_map = {
            "german": "de_core_news_sm",
            "italian": "it_core_news_sm",
            "french": "fr_core_news_sm",
            "spanish": "es_core_news_sm",
            "english": "en_core_web_sm"
        }
        model_name = lang_map.get(language.lower(), "en_core_web_sm")

        # Serialize cold loads, but let active calls retain their own reference
        # if another request evicts the pipeline while it is in use.
        with self._model_lock:
            if model_name in self._models:
                self._models.move_to_end(model_name)
                return self._models[model_name]

            import spacy
            from spacy.pipeline import Sentencizer
            from spacy.tokenizer import Tokenizer
            from spacy.util import compile_infix_regex

            try:
                nlp = spacy.load(model_name, exclude=["ner", "parser"])
            except OSError as error:
                raise MissingLanguageModelError(
                    f"The {language} language model ({model_name}) is missing. "
                    "Run `npm run bootstrap` from the project root, "
                    "then restart the backend."
                ) from error
            # Also recognize semicolons without surrounding whitespace.
            cast(Tokenizer, nlp.tokenizer).infix_finditer = compile_infix_regex(
                [*(nlp.Defaults.infixes or ()), r";"]
            ).finditer
            nlp.add_pipe("sentencizer", config={
                "punct_chars": sorted(set(Sentencizer.default_punct_chars) | {";"}),
            })
            self._models[model_name] = nlp
            if len(self._models) > 2:
                self._models.popitem(last=False)
                # spaCy pipelines hold reference cycles, including large vocabularies.
                gc.collect()
            return nlp

    def process_text(
        self, text: str, language: str = "english", filtering_method: str = "spacy"
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Split text into paragraphs and sentences, and calculate word frequencies.

        Returns:
            A tuple of (paragraphs, word_frequencies).
            paragraphs is a list of {"index": int, "sentences": [{"index": int, "text": str}]}
            word_frequencies is a list of {"word": str, "count": int} sorted by frequency.
        """
        paragraphs_data = []
        word_counts: Counter[str] = Counter()
        word_forms: dict[str, Counter[tuple[str, str, str | None]]] = {}

        text = TextSanitizer.sanitize(text)

        # Split into paragraphs natively to preserve explicit line breaks
        raw_paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

        nlp = self._get_nlp(language)

        # Process the whole paragraph with spaCy in batches
        for p_idx, doc in enumerate(nlp.pipe(raw_paragraphs, batch_size=50)):

            sentences_data = []
            current_sentence = ""
            for sent in doc.sents:
                s_text = sent.text.strip()
                if not s_text:
                    continue
                    
                if current_sentence:
                    # Repair spurious boundaries, but retain explicit semicolon breaks.
                    if (not current_sentence.rstrip('"”’»\')').endswith(";")
                            and (s_text[0].islower() or len(s_text) <= 2 or not any(c.isalpha() for c in s_text))):
                        current_sentence += " " + s_text
                    else:
                        sentences_data.append({
                            "index": len(sentences_data),
                            "text": current_sentence,
                        })
                        current_sentence = s_text
                else:
                    current_sentence = s_text
                    
            if current_sentence:
                sentences_data.append({
                    "index": len(sentences_data),
                    "text": current_sentence,
                })

            paragraphs_data.append(
                {
                    "index": p_idx,
                    "sentences": sentences_data,
                }
            )

            # Counts are local and complete. The legacy filtering_method argument
            # remains accepted for saved intake options; it no longer discards words.
            for token in vocabulary_tokens(doc, nlp, language):
                lemma = unicodedata.normalize("NFC", token.lemma)
                if lemma == "-PRON-":
                    lemma = token.form
                if language.strip().lower() == "german" and token.pos in {"NOUN", "PROPN"}:
                    lemma = lemma.capitalize() if token.pos == "NOUN" else lemma
                else:
                    lemma = lemma.lower()
                word_counts[lemma] += 1
                form = unicodedata.normalize("NFC", token.form)
                word_forms.setdefault(lemma, Counter())[(form, token.pos, token.analysis_form)] += 1

        word_frequencies = [
            {"word": word, "count": count, "forms": [
                {"form": form, "pos": pos, "count": occurrences,
                 **({"analysis_form": analysis_form} if analysis_form else {})}
                for (form, pos, analysis_form), occurrences in sorted(
                    word_forms[word].items(), key=lambda item: (item[0][0], item[0][1], item[0][2] or ""))
            ]}
            for word, count in sorted(word_counts.items(), key=lambda item: (-item[1], item[0]))
        ]
        return paragraphs_data, word_frequencies
