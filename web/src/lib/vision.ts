/**
 * Types for the local crop-condition vision model (ml/scripts/serve.py).
 * The model either predicts a crop + condition, or ABSTAINS when the image is
 * unfamiliar (unlike its training data) or ambiguous between conditions.
 */

export type AbstainReason = "unfamiliar" | "uncertain" | null;

export interface VisionPrediction {
  decision: "predict" | "abstain";
  abstain_reason: AbstainReason;
  /** Raw class label, e.g. "Tomato___Late_blight". */
  label: string;
  crop: string;
  condition: string;
  healthy: boolean;
  /** Temperature-calibrated probability of the top class. */
  confidence: number;
  top_k: { label: string; prob: number }[];
  /** 1 = looks like training data, 0 = beyond the abstention threshold. */
  familiarity: number;
  scores: Record<string, number>;
  threshold: number;
}

export function prettyLabel(label: string): string {
  const [crop, cond] = label.split("___");
  return `${crop.replace(/_/g, " ")} — ${(cond ?? "").replace(/_/g, " ")}`;
}
