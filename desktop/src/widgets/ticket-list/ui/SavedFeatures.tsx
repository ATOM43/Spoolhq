import { CircleX, Pencil, RotateCw, Sparkles, Trash2 } from "lucide-react";

import {
  FeatureChip,
  type Feature,
  type useFeatures,
} from "@/entities/feature";
import { useGeneratePlan } from "@/entities/plan";
import { BlockerLink, type WorkBlocker } from "@/features/new-work";
import { Button, ReasonButton, showToast } from "@/shared/ui";

const ROW = "flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2";

/** Above the list: the briefs without tickets, and those that can't be read. */
export function SavedFeatures({
  project,
  features,
  blockerFor,
  onOpenBrief,
  onDiscard,
}: {
  project: string;
  features: ReturnType<typeof useFeatures>;
  /** Why a feature can't be planned now, as far as the app knows. */
  blockerFor: (id: string | null) => WorkBlocker | null;
  onOpenBrief: (id: string) => void;
  onDiscard: (id: string) => void;
}) {
  if (features.isPending) {
    return <p className="text-sm text-ink-muted">Loading the saved work…</p>;
  }
  if (features.isError) {
    return (
      <p
        role="alert"
        className="flex flex-wrap items-center gap-2 text-sm text-danger"
      >
        Couldn't load the saved work: {features.error.message}
        <Button
          variant="outline"
          size="sm"
          onClick={() => void features.refetch()}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </p>
    );
  }
  const saved = features.data.features.filter((f) => f.tickets.length === 0);
  const { invalid } = features.data;
  if (saved.length === 0 && invalid.length === 0) {
    return null;
  }
  return (
    <section aria-label="Saved, not planned" className="text-sm">
      <h3 className="mb-2 font-semibold">Saved, not planned</h3>
      <ul className="flex flex-col divide-y rounded-lg border">
        {saved.map((feature) => (
          <Saved
            key={feature.id}
            project={project}
            feature={feature}
            blocker={blockerFor(feature.id)}
            onOpenBrief={onOpenBrief}
            onDiscard={onDiscard}
          />
        ))}
        {invalid.map(({ id, file_name, errors }) => (
          <li key={file_name ?? id} className={`${ROW} bg-danger/5`}>
            <CircleX aria-hidden className="size-4 shrink-0 text-danger" />
            <span className="font-mono text-xs break-all">
              {id ?? file_name}
            </span>
            <span className="min-w-0 flex-1 break-words">
              {errors.join(" · ")}
            </span>
            {id !== null ? (
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Discard ${id}`}
                onClick={() => {
                  onDiscard(id);
                }}
              >
                <Trash2 aria-hidden />
                Discard
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Saved({
  project,
  feature,
  blocker,
  onOpenBrief,
  onDiscard,
}: {
  project: string;
  feature: Feature;
  blocker: WorkBlocker | null;
  onOpenBrief: (id: string) => void;
  onDiscard: (id: string) => void;
}) {
  const generate = useGeneratePlan(project);
  const { id } = feature;
  const approved = feature.approved ? `${id} is approved` : null;
  return (
    <li aria-label={id} className={ROW}>
      <FeatureChip id={id} onOpen={onOpenBrief} />
      <span className="min-w-0 flex-1 break-words">{feature.title}</span>
      <span className="flex flex-wrap items-center gap-2">
        <BlockerLink blocker={blocker} />
        <ReasonButton
          variant="outline"
          size="sm"
          aria-label={`Plan ${id}`}
          reason={
            generate.isPending ? "Starting the planner…" : blocker?.reason
          }
          onClick={() => {
            generate.mutate(id, {
              onError: (error) => {
                showToast(
                  `Couldn't start the planner: ${error.message}`,
                  "error",
                );
              },
            });
          }}
        >
          <Sparkles aria-hidden />
          Plan
        </ReasonButton>
        <ReasonButton
          variant="ghost"
          size="sm"
          aria-label={`Edit ${id}`}
          reason={approved}
          onClick={() => {
            onOpenBrief(id);
          }}
        >
          <Pencil aria-hidden />
          Edit
        </ReasonButton>
        <ReasonButton
          variant="ghost"
          size="sm"
          aria-label={`Discard ${id}`}
          reason={approved}
          onClick={() => {
            onDiscard(id);
          }}
        >
          <Trash2 aria-hidden />
          Discard
        </ReasonButton>
      </span>
    </li>
  );
}
