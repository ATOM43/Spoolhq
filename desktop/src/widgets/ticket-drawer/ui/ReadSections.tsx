import {
  Circle,
  CircleCheck,
  CircleQuestionMark,
  CircleX,
  FileDiff,
  SquareTerminal,
  TriangleAlert,
} from "lucide-react";
import type { ReactNode } from "react";

import {
  splitBody,
  TicketChip,
  TicketStatusBadge,
  type JudgedItem,
  type Ticket,
} from "@/entities/ticket";
import { Markdown } from "@/shared/ui";

import { Section } from "./Section";

const VERDICT: Record<
  NonNullable<JudgedItem["result"]> | "none",
  { icon: ReactNode; label: string }
> = {
  met: {
    icon: <CircleCheck aria-hidden className="text-success" />,
    label: "Met",
  },
  not_met: {
    icon: <CircleX aria-hidden className="text-danger" />,
    label: "Not met",
  },
  not_checked: {
    icon: <CircleQuestionMark aria-hidden className="text-warning" />,
    label: "Not checked",
  },
  none: {
    icon: <Circle aria-hidden className="text-ink-muted" />,
    label: "Not reviewed yet",
  },
};

/** How an item is proved, as icon and label; the plan banner gives the reason a check
 * is wrong. */
function CheckLabel({ check }: { check: string | null | undefined }) {
  const [icon, label, tone] =
    check == null
      ? [<FileDiff key="i" />, "Diff · not validated", "text-ink-muted"]
      : check === "diff"
        ? [<FileDiff key="i" />, "Diff", "text-ink-muted"]
        : /^gate:\S+$/.test(check)
          ? [
              <SquareTerminal key="i" />,
              `Gate: ${check.slice(5)}`,
              "text-ink-muted",
            ]
          : [
              <TriangleAlert key="i" />,
              `Invalid check: ${check || "none"}`,
              "text-danger",
            ];
  return (
    <span
      className={`flex items-center gap-1 pl-6 text-xs ${tone} [&_svg]:size-3`}
      title="How this item is proved"
    >
      {icon}
      {label}
    </span>
  );
}

/** Sections 2–5: Scope, Done when, Dependencies and Details, as the file has them. */
export function ReadSections({
  ticket,
  judged,
  all,
  onOpen,
}: {
  ticket: Ticket;
  /** The items as they are judged; undefined while the ticket's detail loads. */
  judged: readonly JudgedItem[] | undefined;
  all: readonly Ticket[];
  onOpen: (id: string) => void;
}) {
  const parts = splitBody(ticket.body);
  const scope = (parts.scope + parts.rest).trim();
  // The daemon says each item's text, correction and verdict; until then, the file's.
  const doneWhen: readonly JudgedItem[] =
    judged ??
    ticket.done_when.map(({ text, check }) => ({
      text,
      check: check ?? null,
      before: null,
      result: null,
      reason: null,
    }));
  const statusOf = new Map(all.map((t) => [t.id, t.meta.status]));
  const dependsOn = ticket.meta.depends_on ?? [];
  const deletions = ticket.meta.allow_deletions ?? [];
  const screens = ticket.meta.screens ?? [];
  const inputs = ticket.meta.inputs ?? [];
  const blocks = all.filter((t) =>
    (t.meta.depends_on ?? []).includes(ticket.id),
  );

  const chips = (ids: readonly string[]) =>
    ids.length === 0 ? (
      <p className="text-sm text-ink-muted">None</p>
    ) : (
      <ul className="flex flex-col gap-1">
        {ids.map((id) => {
          const status = statusOf.get(id);
          return (
            <li key={id} className="flex items-center gap-2 text-sm">
              <TicketChip id={id} met={status === "done"} onOpen={onOpen} />
              {status ? (
                <TicketStatusBadge status={status} />
              ) : (
                <span className="text-danger">Doesn't exist</span>
              )}
            </li>
          );
        })}
      </ul>
    );

  return (
    <>
      <Section title="Scope">
        {scope === "" ? (
          <p className="text-sm text-ink-muted">No scope written.</p>
        ) : (
          <Markdown source={scope} />
        )}
        {inputs.length > 0 ? (
          <>
            <p className="text-xs text-ink-muted">
              Reads these files; it starts only when they are committed
            </p>
            <ul aria-label="Files it reads" className="flex flex-col gap-1">
              {inputs.map((path) => (
                <li key={path} className="font-mono text-sm break-all">
                  {path}
                </li>
              ))}
            </ul>
          </>
        ) : null}
        {deletions.length > 0 ? (
          <>
            <p className="text-xs text-ink-muted">
              May delete these test files
            </p>
            <ul aria-label="Allowed deletions" className="flex flex-col gap-1">
              {deletions.map((glob) => (
                <li key={glob} className="font-mono text-sm">
                  {glob}
                </li>
              ))}
            </ul>
          </>
        ) : null}
        {screens.length > 0 ? (
          <p className="text-sm break-words">Screens: {screens.join(", ")}</p>
        ) : null}
        {ticket.meta.ui_shell ? (
          <p className="text-sm">Builds the app shell</p>
        ) : null}
      </Section>
      <Section title="Done when">
        {doneWhen.length === 0 ? (
          <p className="text-sm text-danger">
            No “Done when” checklist: the reviewer has nothing to check.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {doneWhen.map((item, index) => {
              const kind = item.result ?? "none";
              return (
                <li
                  key={`${String(index)}:${item.text}`}
                  data-review={kind}
                  className="flex flex-col gap-0.5 text-sm"
                >
                  <span className="flex items-start gap-2">
                    <span className="mt-0.5 [&_svg]:size-4">
                      {VERDICT[kind].icon}
                    </span>
                    <span className="flex-1">{item.text}</span>
                    <span className="text-xs whitespace-nowrap text-ink-muted">
                      {VERDICT[kind].label}
                    </span>
                  </span>
                  <CheckLabel check={item.check} />
                  {item.before !== null ? (
                    <span className="pl-6 text-xs break-words text-ink-muted">
                      Before: {item.before}
                    </span>
                  ) : null}
                  {item.reason && item.result !== "met" ? (
                    <span className="pl-6 text-xs text-ink-muted">
                      {item.reason}
                    </span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </Section>
      <Section title="Dependencies">
        <p className="text-xs text-ink-muted">Depends on</p>
        {chips(dependsOn)}
        <p className="text-xs text-ink-muted">Blocks</p>
        {chips(blocks.map((t) => t.id))}
      </Section>
      <Section title="Details">
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
          <dt className="text-ink-muted">Phase</dt>
          <dd>{ticket.meta.phase}</dd>
          <dt className="text-ink-muted">Estimate</dt>
          <dd>{ticket.meta.estimate_h} h</dd>
          <dt className="text-ink-muted">Review required</dt>
          <dd>{ticket.meta.review_required ? "Yes" : "No"}</dd>
        </dl>
      </Section>
    </>
  );
}
