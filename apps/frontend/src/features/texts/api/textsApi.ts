import { getJson, patchJson, postJson, deleteJson } from "../../../shared/api/http";
import type {
  TextData,
  SourceImport,
  ImportPreview,
  TextResponse,
  TextTitle,
  TitlesResponse,
  UploadResponse,
} from "../../../shared/types/contracts";

/**
 * Fetches lightweight text metadata for the selector dropdown.
 */
export const fetchTextTitles = async (): Promise<TextTitle[]> => {
  const json = await getJson<TitlesResponse>("/api/texts/titles");
  // Defensive read compatibility with older APIs/records that serialized nulls.
  const optionalMetadata = (value?: string | null) => {
    const trimmed = value?.trim();
    return trimmed && !/^(null|none|undefined)$/i.test(trimmed) ? trimmed : undefined;
  };
  const titles = (json.titles ?? []).map(text => ({
    ...text,
    author: optionalMetadata(text.author),
    category: optionalMetadata(text.category),
  }));
  // The title endpoint contains typing progress, not translation progress.
  // Read saved sentence checkpoints only for active translation jobs. This works
  // with the running API without restarting its worker or changing learning data.
  return Promise.all(titles.map(async text => {
    if (text.status !== "processing" || !["translating", "waiting_for_capacity"].includes(text.enrichment_stage ?? "")) return text;
    try {
      const story = await fetchStory(text.id);
      return { ...text, translated_sentences: story.original_paragraphs.reduce((count, paragraph) =>
        count + paragraph.sentences.filter(sentence => sentence.translation.trim().length > 0).length, 0) };
    } catch {
      // Keep the title usable; omit an unknown count instead of showing typing progress.
      return text;
    }
  }));
};

/**
 * Fetches a full story payload by backend text id.
 *
 * @param id Text id returned by the titles endpoint.
 */
export const fetchStory = async (id: string): Promise<TextData> => {
  const json = await getJson<TextResponse>(`/api/texts/${id}`);
  return json.data;
};

/**
 * Submits raw text for backend processing and persistence.
 *
 * @param text Raw user input from the editor.
 */
export const postText = async (text: string, language?: string, title?: string, difficultyLevel?: string, author?: string, category?: string, filteringMethod: "spacy" | "llm" = "spacy", sourceImport?: SourceImport, submissionId?: string): Promise<UploadResponse> => {
  const trimmed = text.trim();
  if (!trimmed) {
    throw new Error("Text cannot be empty");
  }
  return postJson<UploadResponse>("/api/texts", { 
    text: trimmed,
    source_import: sourceImport,
    submission_id: submissionId,
    language: language?.trim() || undefined,
    title: title?.trim() || undefined,
    difficulty_level: difficultyLevel?.trim() || undefined,
    author: author?.trim() || undefined,
    category: category?.trim() || undefined,
    filtering_method: filteringMethod,
  });
};

export const updateProgress = async (id: string, sentenceIndex: number): Promise<{completed_sentences: number}> => {
  return postJson<{completed_sentences: number}>(`/api/texts/${id}/progress`, { sentence_index: sentenceIndex });
};

export const resetProgress = async (id: string): Promise<{completed_sentences: number}> => {
  return postJson<{completed_sentences: number}>(`/api/texts/${id}/reset`, {});
};

export const regenerateTopWords = async (id: string, filteringMethod: "spacy" | "llm" = "spacy"): Promise<TextData> => {
  const response = await postJson<{ message: string; data: TextData }>(`/api/texts/${id}/regenerate-words`, {
    filtering_method: filteringMethod
  });
  return response.data;
};

export const updateTextMetadata = async (id: string, language?: string, difficultyLevel?: string, author?: string, category?: string, title?: string, reprocessLanguage = false): Promise<TextResponse> => {
  const payload: Record<string, string | boolean> = { reprocess_language: reprocessLanguage };
  if (title !== undefined) payload.title = title;
  if (language) payload.language = language;
  if (difficultyLevel) payload.difficulty_level = difficultyLevel;
  if (author !== undefined) payload.author = author;
  if (category !== undefined) payload.category = category;
  
  return patchJson<TextResponse>(`/api/texts/${id}`, payload);
};

export const deleteText = async (id: string): Promise<void> => {
  await deleteJson(`/api/texts/${id}`);
};

export const controlWorkflow = (id: string, action: "pause" | "resume" | "retry" | "prioritize", jobId?: number, acknowledgePossibleDuplicateBilling = false): Promise<{ message: string; data: TextData }> =>
  postJson(`/api/texts/${id}/workflow`, { action, job_id: jobId, acknowledge_possible_duplicate_billing: acknowledgePossibleDuplicateBilling });

export const retryEnrichment = async (id: string): Promise<TextData> => {
  const response = await postJson<{ message: string; data: TextData }>(`/api/texts/${id}/retry`, {});
  return response.data;
};

export type AnnotationUpdate = {
  target_type: "original" | "generated";
  sentence_index: number;
  source: string;
  expected_translation: string;
  expected_hints: string[];
  translation: string;
  hints: (string | null)[];
};

export const updateAnnotations = async (id: string, payload: AnnotationUpdate): Promise<TextResponse> =>
  patchJson<TextResponse>(`/api/texts/${id}/annotations`, payload);

export const repairDictionary = async (id: string): Promise<TextData> => {
  const response = await postJson<TextResponse>(`/api/texts/${id}/dictionary/repair`, {});
  return response.data;
};

/** Fetch an editable draft without creating a library record. */
export const previewWebImport = (url: string, language: string): Promise<ImportPreview> =>
  postJson<ImportPreview>("/api/texts/import-preview", { url, language });


export const requestHints = (id: string, targetType: "original" | "generated", sentenceIndex: number, retry = false): Promise<{ message: string }> =>
  postJson(`/api/texts/${id}/hints`, { target_type: targetType, sentence_index: sentenceIndex, retry });
