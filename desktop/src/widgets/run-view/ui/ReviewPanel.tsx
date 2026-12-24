import {
  ArrowRight,
  CircleCheck,
  CircleQuestionMark,
  CircleX,
  Eye,
  OctagonX,
  Undo2,
  type LucideIcon,
} from "lucide-react";

import type { ReviewReport } from "@/entities/run";
import { cn } from "@/shared/lib";
import { Markdown } from "@/shared/ui";

import { Note } from "./Note";

const VERDICT: Record<
  NonNullable<ReviewReport["verdict"]>,
  { icon: LucideIcon; tone: string; label: string }
> = {
  approved: { icon: CircleCheck, tone: "text-success", label: "Approved" },
  changes_requested: {
    icon: CircleX,
    tone: "text-danger",
    label: "Changes requested",
  },
  needs_human: { icon: Eye, tone: "text-warning", label: "Needs a person" },
};

type Item = ReviewReport["items"][number];

const RESULT: Record<
  Item["result"],
  { icon: LucideIcon; tone: string; label: string }
> = {
  met: { icon: CircleCheck, tone: "text-success", label: "Met" },
  not_met: { icon: OctagonX, tone: "text-danger", label: "Not met" },
  not_checked: {
    icon: CircleQuestionMark,
    tone: "text-warning",
    label: "Not checked",
  },
};

type Problem = NonNullable<ReviewReport["product_problems"]>[number];

const KIND: Record<Problem["kind"], string> = {
  breaks: "Breaks something that works",
  duplicates: "Builds something again",
  contradicts: "Goes against a decision",
};

/** The verdict SpoolHQ computed and its rule, then each "Done when" item with its result
 * and evidence, the changes outside the scope, the problems with the rest of the product, and what was ignored in the reviewer's
 * answer. Reasons go through the safe Markdown (untrusted text, never HTML). */
export function ReviewPanel({
  report,
  reviewing,
  ended,
}: {
  report: ReviewReport | null;
  reviewing: boolean;
  ended: boolean;
}) {
  if (report === null) {
    if (reviewing) {
      return <Note busy>Reviewing…</Note>;
    }
    return (
      <Note>
        {ended
          ? "No review in this attempt."
          : "The reviewer checks the diff after the gates pass."}
      </Note>
    );
  }
  if (report.verdict == null) {
    return (
      <Note>
        The reviewer stopped early (
        {(report.stopped ?? "error").replace("_", " ")}) without a verdict.
      </Note>
    );
  }
  const { icon: Icon, tone, label } = VERDICT[report.verdict];
  const met = report.items.filter((item) => item.result === "met").length;
  return (
    <div className="flex flex-col gap-3">
      <p className={cn("flex items-center gap-2 font-semibold", tone)}>
        <Icon aria-hidden className="size-5" />
        {label}
        <span className="text-sm font-normal text-ink-muted">
          · {met} of {report.items.length} met
        </span>
      </p>
      {report.rule ? (
        <p className="text-sm text-ink-muted">
          Computed by SpoolHQ from the results below: {report.rule}.
        </p>
      ) : null}
      {report.summary ? <Markdown source={report.summary} /> : null}
      {report.items.length === 0 ? (
        <Note>This review has no results per “Done when” item.</Note>
      ) : (
        <ul
          aria-label="Done when"
          className="flex flex-col divide-y rounded-md border"
        >
          {report.items.map((item, index) => (
            // Items are in the ticket's order and never reorder.
            <ItemRow key={index} item={item} />
          ))}
        </ul>
      )}
      {report.scope_findings.length > 0 ? (
        <section className="flex flex-col gap-1">
          <h4 className="text-sm font-semibold">Outside the ticket's scope</h4>
          <ul
            aria-label="Outside the ticket's scope"
            className="flex flex-col divide-y rounded-md border"
          >
            {report.scope_findings.map((finding, index) => (
              <li key={index} className="flex gap-2 px-3 py-2 text-sm">
                <OctagonX
                  aria-hidden
                  className="mt-0.5 size-4 shrink-0 text-danger"
                />
                <div className="flex min-w-0 flex-col gap-1">
                  <code className="font-mono break-all">{finding.file}</code>
                  <p className="text-ink-muted">{finding.reason}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : report.rule && report.items.length > 0 ? (
        <p className="text-sm text-ink-muted">
          No change outside the ticket's scope was reported.
        </p>
      ) : null}
      {report.product_problems ? (
        <ProductProblems problems={report.product_problems} />
      ) : null}
      {report.ignored.length > 0 ? (
        <section className="flex flex-col gap-1 text-sm text-ink-muted">
          <h4 className="font-semibold">Ignored in the reviewer's answer</h4>
          <ul aria-label="Ignored in the reviewer's answer">
            {report.ignored.map((line, index) => (
              <li key={index} className="break-words">
                {line}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function ProductProblems({ problems }: { problems: Problem[] }) {
  const title = "Problems with the rest of the product";
  return (
    <section className="flex flex-col gap-1">
      <h4 className="text-sm font-semibold">{title}</h4>
      {problems.length === 0 ? (
        <p className="text-sm text-ink-muted">None were found.</p>
      ) : (
        <ul
          aria-label={title}
          className="flex flex-col divide-y rounded-md border"
        >
          {problems.map((problem, index) => (
            <ProblemRow key={index} problem={problem} />
          ))}
        </ul>
      )}
    </section>
  );
}

function ProblemRow({ problem }: { problem: Problem }) {
  const {
    icon: Icon,
    tone,
    label,
  } = problem.covered_by
    ? {
        icon: ArrowRight,
        tone: "text-ink-muted",
        label: `Left for ${problem.covered_by}`,
      }
    : { icon: Undo2, tone: "text-danger", label: "Sent back" };
  return (
    <li className="flex flex-col gap-1 px-3 py-2 text-sm">
      <p className="flex flex-wrap items-center gap-x-2 font-medium">
        {KIND[problem.kind]}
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
      <div className="flex flex-col">
        <span className="font-medium">Fix</span>
        <Markdown source={problem.fix} />
      </div>
    </li>
  );
}

function ItemRow({ item }: { item: Item }) {
  const { icon: Icon, tone, label } = RESULT[item.result];
  return (
    <li className="flex gap-2 px-3 py-2 text-sm">
      <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", tone)} />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="font-medium">
          <span className={tone}>{label}: </span>
          {item.text}
        </p>
        {item.downgraded ? (
          <p className="text-warning">Downgraded: {item.downgraded}.</p>
        ) : null}
        {item.evidence.length > 0 ? (
          <ul aria-label="Evidence" className="flex flex-col">
            {item.evidence.map((entry, index) => (
              <li key={index}>
                <code className="font-mono text-xs break-all">
                  {entry.file} · {entry.location}
                </code>
              </li>
            ))}
          </ul>
        ) : null}
        <div className="text-ink-muted">
          <Markdown source={item.reason} />
        </div>
      </div>
    </li>
  );
}
