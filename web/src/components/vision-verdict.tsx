"use client";

import { CircleHelp, ScanSearch, ShieldAlert, Leaf, Bug } from "lucide-react";
import type { VisionPrediction } from "@/lib/vision";
import { prettyLabel } from "@/lib/vision";

interface Props {
  prediction: VisionPrediction | null;
  loading: boolean;
  error: string | null;
}

/** Shows the local model's verdict — or, just as importantly, its refusal. */
export function VisionVerdict({ prediction, loading, error }: Props) {
  if (loading) {
    return <p className="text-sm text-muted-foreground">Running the crop-condition model…</p>;
  }
  if (error) {
    return (
      <p className="rounded-lg bg-secondary/50 px-3 py-2 text-sm text-muted-foreground">{error}</p>
    );
  }
  if (!prediction) {
    return <p className="text-sm text-muted-foreground">Upload a leaf photo to classify it.</p>;
  }

  const p = prediction;
  const pct = (x: number) => (x >= 0.995 ? "≥99%" : x < 0.005 ? "<1%" : `${Math.round(x * 100)}%`);

  if (p.decision === "abstain") {
    const unfamiliar = p.abstain_reason === "unfamiliar";
    return (
      <div className="space-y-3">
        <div className="flex items-start gap-3 rounded-lg border border-amber-300/60 bg-amber-50 p-3 text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          {unfamiliar ? <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0" /> : <CircleHelp className="mt-0.5 h-5 w-5 shrink-0" />}
          <div className="space-y-1 text-sm">
            <p className="font-semibold">
              {unfamiliar ? "Prediction withheld — unfamiliar image" : "Prediction withheld — too uncertain"}
            </p>
            <p className="leading-relaxed">
              {unfamiliar
                ? "This photo doesn't resemble anything the model was trained on (a different crop, an unknown disease, no leaf in frame, or very different imaging conditions). Rather than guess, it declines to answer."
                : "The image looks like a familiar leaf, but the model can't separate the likely conditions with enough confidence."}
            </p>
            <p className="text-xs opacity-80">
              Try a close-up of a single leaf, filling the frame, in even daylight — or consult an agronomist.
            </p>
          </div>
        </div>
        <p className="text-xs text-muted-foreground">
          For reference only, the closest known class was {prettyLabel(p.label)} ({pct(p.confidence)}). Don&apos;t act on it.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-secondary text-primary">
          {p.healthy ? <Leaf className="h-5 w-5" /> : <Bug className="h-5 w-5" />}
        </span>
        <div className="flex-1">
          <h3 className="text-lg font-semibold leading-tight">{p.condition}</h3>
          <p className="text-xs text-muted-foreground">{p.crop}</p>
        </div>
        <span className="rounded-full bg-secondary px-3 py-1 text-xs font-medium">
          {pct(p.confidence)} calibrated confidence
        </span>
      </div>
      <div className="space-y-1.5">
        {p.top_k.map((t) => (
          <div key={t.label} className="flex items-center gap-2 text-xs">
            <span className="w-56 truncate text-muted-foreground">{prettyLabel(t.label)}</span>
            <div className="h-2 flex-1 overflow-hidden rounded-full bg-secondary">
              <div className="h-full rounded-full bg-primary" style={{ width: `${t.prob * 100}%` }} />
            </div>
            <span className="w-10 text-right tabular-nums">{pct(t.prob)}</span>
          </div>
        ))}
      </div>
      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <ScanSearch className="h-3.5 w-3.5" />
        Passed the unfamiliar-image check — this photo resembles the model&apos;s training data.
      </p>
    </div>
  );
}
