import { CircleX, Lock, Plus } from "lucide-react";

import {
  FeatureStateLabel,
  type BriefKind,
  type FeatureDetail,
} from "@/entities/feature";
import { Button, Markdown } from "@/shared/ui";

import { KINDS } from "../model/kinds";

/** A brief that can't be changed, as it was approved. Its text is untrusted. */
export function BriefView({
  feature,
  onNew,
  onClose,
}: {
  feature: FeatureDetail;
  /** Describe the change as new work of the same kind. */
  onNew: (kind: BriefKind) => void;
  onClose: () => void;
}) {
  return (
    <div className="flex flex-col gap-4">
      {feature.title !== null ? (
        <h3 className="font-semibold break-words">{feature.title}</h3>
      ) : null}
      <p className="flex flex-wrap items-center gap-x-3 text-sm text-ink-muted">
        <FeatureStateLabel feature={feature} />
        {feature.created ? <span>Created {feature.created}</span> : null}
      </p>
      {feature.errors.length > 0 ? (
        <ul className="flex flex-col gap-1 text-sm">
          {feature.errors.map((error) => (
            <li key={error} className="flex items-start gap-2">
              <CircleX
                aria-hidden
                className="mt-0.5 size-4 shrink-0 text-danger"
              />
              <span className="min-w-0 break-words">{error}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {feature.text !== null ? (
        <div
          role="region"
          aria-label="Brief"
          tabIndex={0}
          className="max-h-[50vh] overflow-auto rounded-md border p-4 break-words"
        >
          <Markdown source={feature.text} htmlAsText />
        </div>
      ) : null}
      {/* Without a text the errors above are the reason. */}
      {feature.edit_blocked !== null && feature.text !== null ? (
        <p className="flex items-center gap-2 text-sm text-ink-muted">
          <Lock aria-hidden className="size-4 shrink-0" />
          {feature.edit_blocked}
        </p>
      ) : null}
      <div className="flex flex-wrap justify-end gap-2">
        {feature.approved ? (
          <Button
            variant="outline"
            onClick={() => {
              onNew(feature.kind);
            }}
          >
            <Plus aria-hidden />
            {KINDS[feature.kind].again}
          </Button>
        ) : null}
        <Button variant="outline" onClick={onClose}>
          Close
        </Button>
      </div>
    </div>
  );
}
