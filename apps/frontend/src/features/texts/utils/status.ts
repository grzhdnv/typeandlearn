/**
 * Truthful status and badge computation for AI enrichment jobs.
 */

export type BadgeVariant = "queue" | "translating" | "vocab" | "error" | "ready";

export interface StatusBadgeInfo {
  label: string;
  variant: BadgeVariant;
  isSpinning: boolean;
  canRetry: boolean;
  description: string;
}

export function getStatusBadgeInfo(
  status: string,
  stage?: string | null,
  completedCount?: number,
  totalCount?: number
): StatusBadgeInfo {
  const normStatus = (status || "").toLowerCase();
  const normStage = (stage || "").toLowerCase();

  if (normStatus === "failed" || normStage === "failed") {
    return {
      label: "ENRICHMENT FAILED",
      variant: "error",
      isSpinning: false,
      canRetry: true,
      description: "AI enrichment encountered an error and stopped.",
    };
  }

  if (normStage === "waiting_for_capacity") {
    return {
      label: "WAITING FOR AI CAPACITY...",
      variant: "queue",
      isSpinning: true,
      canRetry: false,
      description: "Enrichment will resume automatically when the provider allowance resets. Your source and saved results are preserved.",
    };
  }

  if (["preprocessing", "analyzing_metadata", "filtering_words"].includes(normStage)) {
    return {
      label: normStage === "preprocessing" ? "PREPARING TEXT..." : normStage === "analyzing_metadata" ? "READING METADATA..." : "FILTERING WORDS...",
      variant: "queue",
      isSpinning: true,
      canRetry: false,
      description: "Your source is saved. Preparing sentences and vocabulary in the background.",
    };
  }

  if (normStage === "generating_practice") {
    return {
      label: "GENERATING VOCAB...",
      variant: "vocab",
      isSpinning: true,
      canRetry: false,
      description: "Extracting key vocabulary and generating practice drills.",
    };
  }

  if (normStage === "translating") {
    const counter =
      typeof completedCount === "number" && typeof totalCount === "number" && totalCount > 0
        ? ` (${completedCount}/${totalCount})`
        : "";
    return {
      label: `TRANSLATING${counter}...`,
      variant: "translating",
      isSpinning: true,
      canRetry: false,
      description: "Translating sentences and generating lexical hints.",
    };
  }

  if (normStatus === "pending" || normStage === "queued") {
    return {
      label: "IN QUEUE",
      variant: "queue",
      isSpinning: false,
      canRetry: false,
      description: "Waiting for background worker.",
    };
  }

  if (normStatus === "processing") {
    return {
      label: "PROCESSING...",
      variant: "translating",
      isSpinning: true,
      canRetry: false,
      description: "Enrichment job in progress.",
    };
  }

  return {
    label: "READY",
    variant: "ready",
    isSpinning: false,
    canRetry: false,
    description: "Fully processed and ready for practice.",
  };
}
