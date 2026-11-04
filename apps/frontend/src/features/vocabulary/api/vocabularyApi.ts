import { getJson, postJson, patchJson } from "../../../shared/api/http";

export type VocabularyWord = {
  word: string; translation: string | null; count: number; language_count: number; text_count: number; learned: boolean; word_kinds: string[];
};
export type VocabularyPageData = {
  language: string; languages: string[]; text_id: number | null;
  texts: { id: number; title: string; language: string }[];
  words: VocabularyWord[]; total: number; occurrences: number; offset: number; limit: number; incomplete_texts: number;
};
export type VocabularyDetail = {
  word: string; language: string; translation: string | null; message?: string | null;
  sources: { text_id: number; title: string; count: number }[];
  learned: boolean; forms: { form: string; pos: string; count: number; analysis_form?: string }[];
};
export const fetchVocabulary = (query: URLSearchParams) =>
  getJson<VocabularyPageData>(`/api/vocabulary?${query}`);
export const fetchVocabularyWord = (language: string, word: string) =>
  getJson<VocabularyDetail>(`/api/vocabulary/word?${new URLSearchParams({ language, word })}`);
export const lookupVocabularyWord = (language: string, word: string) =>
  postJson<VocabularyDetail>("/api/vocabulary/lookup", { language, word });

export const setVocabularyLearned = (language: string, word: string, learned: boolean) =>
  patchJson<VocabularyDetail>("/api/vocabulary/learned", { language, word, learned });
export const rebuildTextVocabulary = (id: number) =>
  postJson(`/api/texts/${id}/vocabulary/rebuild`, {});
