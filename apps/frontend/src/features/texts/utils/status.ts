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
  translatedCount?: number,
  totalCount?: number
): StatusBadgeInfo {
  const normStatus = (status || "").toLowerCase();
  const normStage = (stage || "").toLowerCase();

  const workStates: Record<string, [string, BadgeVariant]> = {
    paused: ["PAUSED", "queue"], retry_at: ["WAITING TO RETRY", "queue"],
    waiting_for_budget: ["WAITING FOR ALLOWANCE", "queue"],
    blocked_configuration: ["CONFIGURATION NEEDED", "error"],
    needs_review: ["REVIEW NEEDED", "error"], unknown_outcome: ["PROVIDER OUTCOME UNCERTAIN", "error"],
  };
  if (workStates[normStatus]) {
    const [label, variant] = workStates[normStatus];
    return { label, variant, isSpinning: false, canRetry: false,
      description: "Saved practice remains available. Open the text to review or resume this step." };
  }

  if (normStatus === "failed" || normStage === "failed") {
    return {
      label: "ENRICHMENT FAILED",
      variant: "error",
      isSpinning: false,
      canRetry: true,
      description: "AI enrichment encountered an error and stopped.",
    };
  }

  const counter = typeof translatedCount === "number" && typeof totalCount === "number" && totalCount > 0
    ? ` (${translatedCount}/${totalCount})` : "";

  if (normStage === "waiting_for_capacity") {
    return {
      label: `WAITING FOR AI CAPACITY${counter}...`,
      variant: "queue",
      isSpinning: true,
      canRetry: false,
      description: "Requests are queued for an available slot under the app or provider limits and will resume automatically. Saved translations are preserved.",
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
    return {
      label: `TRANSLATING${counter}...`,
      variant: "translating",
      isSpinning: true,
      canRetry: false,
      description: "Saving sentence translations. Optional hints are generated separately.",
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
