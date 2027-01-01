import { Check, Copy } from "lucide-react";
import type { ReactNode } from "react";

import type { ContextView } from "@/entities/project";
import { Button, useCopy } from "@/shared/ui";

/** With more entries a part starts closed. */
const SHORT = 3;

/** What `CONTEXT.md` doesn't have: features that were cut to fit, and claims that no code
 * shows. All of it comes from the model and the repository, so it is plain text. */
export function BesideText({ view }: { view: ContextView }) {
  const count =
    view.shortened.length + view.left_out.length + view.unconfirmed.length;
  return count === 0 ? null : (
    <div
      role="group"
      aria-label="Not in the text"
      tabIndex={0} // so that the keyboard can scroll it
      className="flex max-h-72 flex-col gap-2 overflow-y-auto rounded-md p-px outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50"
    >
      <Features title="Shortened to fit" features={view.shortened} />
      <Features title="Left out" features={view.left_out} />
      <Part
        title="Couldn't be confirmed in the code"
        count={view.unconfirmed.length}
      >
        {view.unconfirmed.map((claim, index) => (
          <li key={index} className="break-words">
            <p>{claim.claim}</p>
            <p className="text-ink-muted">
              {claim.source !== null ? (
                <>
                  <code className="font-mono text-xs break-all">
                    {claim.source}
                  </code>
                  {claim.why ? ": " : ""}
                </>
              ) : null}
              {claim.why}
            </p>
          </li>
        ))}
      </Part>
    </div>
  );
}

function Features({
  title,
  features,
}: {
  title: string;
  features: ContextView["shortened"];
}) {
  return (
    <Part title={title} count={features.length}>
      {features.map((feature, index) => (
        <li key={index} className="flex items-start gap-3">
          <div className="min-w-0 flex-1 break-words">
            <p className="font-medium">{feature.name}</p>
            <p>{feature.what}</p>
          </div>
          <CopyText name={feature.name} text={feature.what} />
        </li>
      ))}
    </Part>
  );
}

function Part({
  title,
  count,
  children,
}: {
  title: string;
  count: number;
  children: ReactNode;
}) {
  if (count === 0) {
    return null;
  }
  const label = `${title} (${String(count)})`;
  return (
    <details
      open={count <= SHORT}
      className="shrink-0 rounded-md border text-sm"
    >
      <summary className="cursor-pointer rounded-md px-3 py-2 font-medium outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50">
        {label}
      </summary>
      <ul aria-label={label} className="flex flex-col gap-3 border-t px-3 py-2">
        {children}
      </ul>
    </details>
  );
}

function CopyText({ name, text }: { name: string; text: string }) {
  const { state, copy } = useCopy(text);
  return (
    <Button
      variant="ghost"
      size="sm"
      aria-label={`Copy the text of ${name}`}
      onClick={() => void copy()}
    >
      {state === "copied" ? <Check aria-hidden /> : <Copy aria-hidden />}
      <span aria-live="polite">
        {state === "copied"
          ? "Copied"
          : state === "failed"
            ? "Select and copy"
            : "Copy"}
      </span>
    </Button>
  );
}
