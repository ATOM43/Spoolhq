import { ArrowRight, ListTodo, Replace, Undo2 } from "lucide-react";
import type { ReactNode } from "react";

import type { Schemas } from "@/shared/api";
import { cn } from "@/shared/lib";
import { Markdown } from "@/shared/ui";

import { isFollowUp, replacesDecision } from "../model/follow-ups";

type Problem = Schemas["ProductProblem"];

const KIND: Record<Problem["kind"], string> = {
  breaks: "Breaks something that works",
  duplicates: "Builds something again",
  contradicts: "Goes against a decision",
};

/** Which rule it clashes with: the UI spec's files, or a decision. */
function kindOf({ kind, against }: Problem): string {
  const ui =
    against.file === "docs/ui/spec.md" ||
    against.file.startsWith("docs/ui/screens/");
  return kind === "contradicts" && ui ? "Goes against the UI spec" : KIND[kind];
}

/** A clash with the rest of the product: what became of it, both places, the problem, when
 * someone runs into it and the fix. The texts are the reviewer's, so untrusted. */
export function ProblemRow({
  problem,
  action,
}: {
  problem: Problem;
  action?: ReactNode;
}) {
  const replaces = replacesDecision(problem);
  const {
    icon: Icon,
    tone,
    label,
  } = replaces
    ? { icon: Replace, tone: "text-ink-muted", label: replaces }
    : problem.covered_by
      ? {
          icon: ArrowRight,
          tone: "text-ink-muted",
          label: `Left for ${problem.covered_by}`,
        }
      : isFollowUp(problem)
        ? { icon: ListTodo, tone: "text-ink-muted", label: "Follow-up" }
        : { icon: Undo2, tone: "text-danger", label: "Sent back" };
  return (
    <li className="flex flex-col gap-1 px-3 py-2 text-sm">
      <p className="flex flex-wrap items-center gap-x-2 font-medium">
        {action}
        {kindOf(problem)}
        <span className={cn("flex items-center gap-1 font-normal", tone)}>
          <Icon aria-hidden className="size-4 shrink-0" />
          {label}
        </span>
      </p>
      <ul aria-label="Places" className="flex flex-col">
        {[problem, problem.against].map((place, index) => (
          <li key={index}>
            <code className="font-mono text-xs break-all">
              {place.file} · {place.location}
            </code>
          </li>
        ))}
      </ul>
      <div className="text-ink-muted">
        <Markdown source={problem.problem} />
      </div>
      {problem.when ? (
        <div className="flex flex-col">
          <span className="font-medium">When</span>
          <p className="break-words">{problem.when}</p>
        </div>
      ) : null}
      <div className="flex flex-col">
        <span className="font-medium">Fix</span>
        <Markdown source={problem.fix} />
      </div>
    </li>
  );
}
