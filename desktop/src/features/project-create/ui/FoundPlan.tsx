import { useMutation } from "@tanstack/react-query";
import { CircleAlert, ListChecks, RotateCw } from "lucide-react";

import { Button } from "@/shared/ui";

import {
  inspectFolder,
  lookError,
  type Folder,
  type FoundPlan as Found,
} from "../model/api";
import { Looking } from "./FolderStep";
import { Uncommitted } from "./Uncommitted";

/** What a repository's plan has, and why it can't be opened. Its texts are plain text. */
export function FoundPlan({
  plan,
  folder,
  onAgain,
}: {
  plan: Found;
  folder: string;
  onAgain: (found: Folder) => void;
}) {
  const look = useMutation({ mutationFn: inspectFolder });
  const error = lookError(look.error);
  return (
    <section
      aria-label="Plan"
      className="flex flex-col items-start gap-2 text-sm [&_svg]:size-4 [&_svg]:shrink-0"
    >
      <p className="flex items-start gap-2">
        <ListChecks aria-hidden className="mt-0.5 text-accent" />
        <span className="min-w-0 wrap-anywhere">
          {plan.tickets} {plan.tickets === 1 ? "ticket" : "tickets"},{" "}
          {plan.done} done, on {plan.branch}
        </span>
      </p>
      <Uncommitted entries={plan.dirty} branch={plan.branch} />
      {plan.problem === null ? null : (
        <>
          <p role="alert" className="flex items-start gap-2 text-danger">
            <CircleAlert aria-hidden className="mt-0.5" />
            <span className="min-w-0 wrap-anywhere whitespace-pre-line">
              {plan.problem}
            </span>
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              look.mutate(folder, { onSuccess: onAgain });
            }}
          >
            <RotateCw aria-hidden />
            Check again
          </Button>
        </>
      )}
      {look.isPending ? <Looking /> : null}
      {error ? (
        <p role="alert" className="text-danger">
          {error}
        </p>
      ) : null}
      <p className="text-ink-muted">
        Its commands come from the repository. Nothing runs before you confirm
        them.
      </p>
    </section>
  );
}
