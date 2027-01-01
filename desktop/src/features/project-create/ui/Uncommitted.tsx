import { Info } from "lucide-react";

/** The repository's uncommitted changes, as information: opening leaves them alone. */
export function Uncommitted({
  entries,
  branch,
}: {
  entries: readonly string[];
  branch: string;
}) {
  if (entries.length === 0) {
    return null;
  }
  return (
    <div className="w-full rounded-lg border p-3">
      <p className="flex items-start gap-2">
        <Info aria-hidden className="mt-0.5 text-accent" />
        <span className="min-w-0 wrap-anywhere">
          {entries.length} uncommitted{" "}
          {entries.length === 1 ? "change" : "changes"} on {branch}. Opening
          changes nothing in them.
        </span>
      </p>
      <ul className="mt-2 ml-6 max-h-32 overflow-auto font-mono text-xs">
        {entries.map((entry) => (
          <li key={entry} className="whitespace-pre">
            {entry}
          </li>
        ))}
      </ul>
    </div>
  );
}
