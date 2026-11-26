import type { HintAlignment } from "../../features/typing/core/hints";

/**
 * Sentence item in original text paragraphs.
 */
export type HintGroup = {
  alignment?: HintAlignment | null;
  available?: boolean;
  source_indices?: number[] | null;
  words: string[];
  hint: string;
  reason?: string | null;
  review_kind?: "source" | "hint" | null;
  grammar_note?: string | null;
};

/**
 * Sentence item in original text paragraphs.
 */
export type AlignmentMetadata = {
  mode: "aligned" | "partial" | "unavailable" | "manual";
  source_coverage: number | null;
  target_coverage: number | null;
  derivation_version: string;
  review_reason: string | null;
  raw_projection: string | null;
  offset_unit: "unicode_codepoint_bmp" | "uninterpreted";
};
export type WorkItem = {
  id: number; operation: string; state: string; sentence_id?: number | null;
  sentence_number?: number | null;
  exercise_index?: number | null; retry_at?: string | null; error_code?: string | null;
  message?: string | null; attempts: number;
};

export type OptionalWork = { status: "pending" | "ready" | "partial" | "failed" | "skipped" | "unknown"; error?: string | null };

export type Sentence = {
  index: number;
  text: string;
  translation: string;
  translation_hints: HintGroup[];
  alignment_metadata?: AlignmentMetadata | null;
  hint_status?: "missing" | "queued" | "generating" | "failed" | "ready" | "partial" | "unavailable";
};

/**
 * Paragraph grouping of source sentences.
 */
export type Paragraph = {
  index: number;
  sentences: Sentence[];
};

/**
 * Generated practice sentence with translation metadata.
 */
export type PracticeSentence = {
  index: number;
  sentence: string;
  translation: string;
  translation_hints: HintGroup[];
  alignment_metadata?: AlignmentMetadata | null;
  hint_status?: "missing" | "queued" | "generating" | "failed" | "ready" | "partial" | "unavailable";
};

/**
 * Top frequency word with optional translation.
 */
export type TopWord = {
  word: string;
  translation?: string | null;
  count: number;
  language_count: number;
};

/**
 * Canonical text payload returned by the backend.
 */
export type CaptionCue = { start: number; end: number; text: string };
export type SourceImport = {
  url: string;
  kind: "article" | "youtube";
  title: string;
  author: string;
  language: string;
  caption_type?: "manual" | "automatic" | null;
  original_text: string;
  cues: CaptionCue[];
};
export type ImportPreview = { text: string; source: SourceImport; warning: string };

export type TextData = {
  source_import?: SourceImport | null;
  source_text?: string | null;
  id?: number;
  title: string;
  status: string;
  language: string;
  difficulty_level: string;
  author?: string;
  category?: string;
  word_count: number;
  completed_sentences: number;
  total_sentences: number;
  estimated_time_minutes: number;
  completed_sentence_indices?: number[];
  work?: WorkItem[];
  workflow_paused?: boolean;
  readiness?: {
    source: "pending" | "ready";
    translations: "pending" | "partial" | "ready";
    hints: "pending" | "partial" | "ready" | "unavailable";
    exercises: OptionalWork;
    dictionary: OptionalWork;
  };
  original_paragraphs: Paragraph[];
  practice_sentences: PracticeSentence[];
  top_words: TopWord[];
  enrichment_stage?: string;
  error_message?: string;
};

/**
 * Lightweight title record used in text selection lists.
 */
export type TextTitle = {
  has_active_work?: boolean;
  translated_sentences?: number;
  id: string;
  title: string;
  status: string;
  language: string;
  difficulty_level: string;
  author?: string;
  category?: string;
  word_count: number;
  completed_sentences: number;
  total_sentences: number;
  estimated_time_minutes: number;
  enrichment_stage?: string;
  error_message?: string;
};

/**
 * API response for all stored text entries.
 */
export type TextsResponse = {
  message: string;
  data: TextData[];
};

/**
 * API response containing text titles only.
 */
export type TitlesResponse = {
  message: string;
  titles: TextTitle[];
};

/**
 * API response containing a single text entry.
 */
export type TextResponse = {
  message: string;
  data: TextData;
};

/**
 * API response returned after successful text submission.
 */
export type UploadResponse = {
  message: string;
  text: string;
  id?: number;
};

/**
 * Persisted typing practice session drill record.
 */
export type PracticeSession = {
  id: number;
  owner_id: string;
  text_id: number;
  sentence_index: number;
  sentence_text: string;
  target_type: string;
  net_wpm: number;
  raw_wpm: number;
  accuracy: number;
  active_seconds: number;
  mistake_count: number;
  mistakes_detail?: Array<Record<string, unknown>>;
  completed_at: string;
};

/**
 * Creation payload sent upon completing a typing drill.
 */
export type PracticeSessionCreatePayload = {
  text_id: number;
  sentence_index: number;
  sentence_text: string;
  target_type?: string;
  net_wpm: number;
  raw_wpm: number;
  accuracy: number;
  active_seconds: number;
  mistake_count: number;
  mistakes_detail?: Array<Record<string, unknown>>;
  mistaken_words?: string[];
};

/**
 * Frequently missed vocabulary item with mistake counts.
 */
export type WeakWord = {
  id: number;
  owner_id: string;
  language: string;
  word: string;
  mistake_count: number;
  practice_count: number;
  last_mistake_at: string;
};

/**
 * Progression data point tracking WPM and accuracy over time.
 */
export type SessionTrendPoint = {
  session_id: number;
  completed_at: string;
  net_wpm: number;
  accuracy: number;
};

/**
 * Aggregate lifetime KPIs and recent progression metrics.
 */
export type AnalyticsSummary = {
  total_drills: number;
  total_practice_seconds: number;
  avg_net_wpm: number;
  peak_net_wpm: number;
  avg_accuracy: number;
  total_mistakes: number;
  recent_trend: SessionTrendPoint[];
};

/**
 * Current user profile and identity introspection.
 */
export type UserProfile = {
  owner_id: string;
  auth_mode: string;
  authenticated: boolean;
};
