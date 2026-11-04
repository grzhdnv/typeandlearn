"""Account-wide and text-scoped views of the same saved vocabulary."""

import unicodedata

from repositories.text_repository import TextRepository
from schemas.vocabulary import (VocabularyDetail, VocabularyPage, VocabularySort,
                                VocabularySource, VocabularyText, VocabularyWord, VocabularyKind, LearningStatus)
from services.dictionary_service import DictionaryService
from services.word_selection import collect_forms, filter_word_rows, rank_words, word_kind

LANGUAGES = {name.lower(): name for name in ("German", "French", "Italian", "Spanish", "English")}


def canonical_language(language: str) -> str:
    value = LANGUAGES.get(language.strip().lower())
    if value is None:
        raise ValueError("Choose German, French, Italian, Spanish, or English")
    return value


class VocabularyService:
    def __init__(self, repository: TextRepository, dictionary: DictionaryService):
        self._repository = repository
        self._dictionary = dictionary

    def browse(self, owner_id: str, language: str | None = None, text_id: int | None = None,
               query: str = "", sort: VocabularySort = "frequency", offset: int = 0,
               limit: int = 50, kind: VocabularyKind = "all",
               status: LearningStatus = "learning") -> VocabularyPage:
        texts = [VocabularyText(id=tid, title=title, language=LANGUAGES.get(lang.strip().lower(), lang))
                 for tid, title, lang in self._repository.load_vocabulary_texts(owner_id)]
        languages = sorted({text.language for text in texts if text.language.lower() in LANGUAGES})
        selected_text = next((text for text in texts if text.id == text_id), None)
        if text_id is not None and selected_text is None:
            raise IndexError("Text not found")
        language = canonical_language(language or (selected_text.language if selected_text else None)
                                      or (languages[0] if languages else "German"))
        if selected_text and selected_text.language != language:
            raise ValueError("The selected text belongs to another language")
        all_rows = self._repository.load_vocabulary_rows(owner_id, language)
        definitions = {word.word: word.translation for word in rank_words(all_rows)}
        definitions.update(self._repository.load_definitions(owner_id, language))
        learned = self._repository.load_learned_words(owner_id, language)
        rows = filter_word_rows(all_rows, kind)
        global_words = {word.word: word for word in rank_words(rows)}
        scoped_rows = rows if text_id is None else [row for row in rows if row.text_id == text_id]
        scoped_words = rank_words(scoped_rows)
        sources: dict[str, set[int]] = {}
        for row in rows:
            sources.setdefault(unicodedata.normalize("NFC", row.word), set()).add(row.text_id)
        kinds_by_word: dict[str, set[str]] = {}
        for row in scoped_rows:
            kinds = kinds_by_word.setdefault(unicodedata.normalize("NFC", row.word), set())
            kinds.update(word_kind(form["pos"]) for form in row.forms or [])
            if row.forms is None:
                kinds.add("unclassified")
        search = unicodedata.normalize("NFC", query.strip()).casefold()
        words = [VocabularyWord(word=word.word, count=word.count,
                                language_count=global_words[word.word].count,
                                translation=definitions[word.word],
                                text_count=len(sources[word.word]), learned=word.word in learned,
                                word_kinds=sorted(kinds_by_word[word.word]))
                 for word in scoped_words if search in word.word.casefold()
                 and (status == "all" or (word.word in learned) == (status == "learned"))]
        if sort == "alphabetical":
            words.sort(key=lambda word: word.word)
        offset = min(offset, max(0, ((len(words) - 1) // limit) * limit))
        return VocabularyPage(language=language, languages=languages,
                              texts=sorted([text for text in texts if text.language == language],
                                           key=lambda text: (text.title, text.id)),
                              text_id=text_id, total=len(words), occurrences=sum(word.count for word in words),
                              words=words[offset:offset + limit], offset=offset, limit=limit,
                              incomplete_texts=len({row.text_id for row in all_rows if row.forms is None
                                                    and (text_id is None or row.text_id == text_id)}))

    def detail(self, owner_id: str, language: str, word: str) -> VocabularyDetail:
        language = canonical_language(language)
        word = unicodedata.normalize("NFC", word)
        rows = [row for row in self._repository.load_vocabulary_rows(owner_id, language)
                if unicodedata.normalize("NFC", row.word) == word]
        if not rows:
            raise IndexError("Word not found")
        entry = rank_words(rows)[0]
        entry.translation = self._repository.load_definitions(owner_id, language).get(word, entry.translation)
        titles = {tid: title for tid, title, _ in self._repository.load_vocabulary_texts(owner_id)}
        counts: dict[int, int] = {}
        for row in rows:
            counts[row.text_id] = counts.get(row.text_id, 0) + row.count
        return VocabularyDetail(word=word, language=language, translation=entry.translation,
                                learned=word in self._repository.load_learned_words(owner_id, language),
                                forms=collect_forms(rows), sources=sorted([VocabularySource(text_id=tid, title=titles[tid], count=count)
                                                for tid, count in counts.items() if tid in titles],
                                               key=lambda source: (-source.count, source.title, source.text_id)))

    def set_learned(self, owner_id: str, language: str, word: str, learned: bool) -> VocabularyDetail:
        detail = self.detail(owner_id, language, word)
        self._repository.set_word_learned(owner_id, detail.language, detail.word, learned)
        detail.learned = learned
        return detail

    def lookup(self, owner_id: str, language: str, word: str) -> VocabularyDetail:
        """Reuse account-language definitions; external lookup requires an explicit POST."""
        detail = self.detail(owner_id, language, word)
        if detail.translation:
            return detail
        definition = self._dictionary.translate_word(detail.word, detail.language)
        if definition and definition.strip():
            for source in detail.sources:
                self._repository.fill_missing_word_definition(source.text_id, owner_id, detail.language,
                                                              detail.word, definition)
        result = self.detail(owner_id, language, word)
        if not result.translation:
            result.message = "No definition available. You can try again later."
        return result
