import { RefreshCw } from "lucide-react";

import type { Plan } from "@/entities/plan";
import { Button } from "@/shared/ui";

type Missing = Plan["missing_inputs"];

const STATES: Record<Missing[number]["state"], string> = {
  missing: "missing",
  empty: "there, but empty",
  uncommitted: "there, but not committed",
};

/** The files the draft's tickets read and the repository doesn't have, once per path. */
export function MissingFileList({
  files,
  onOpen,
}: {
  files: Missing;
  /** Opens a ticket that needs the file; without it the ids are plain text. */
  onOpen?: (id: string) => void;
}) {
  return (
    <ul aria-label="Missing files" className="mt-1 flex flex-col gap-1">
      {files.map((file) => (
        <li key={file.path} className="break-words">
          <code className="font-mono text-xs break-all">{file.path}</code> ·{" "}
          {STATES[file.state]} · for{" "}
          {file.ticket_ids.map((id, index) => (
            <span key={id}>
              {index > 0 ? ", " : ""}
              {onOpen ? (
                <button
                  type="button"
                  className="text-accent underline"
                  onClick={() => {
                    onOpen(id);
                  }}
                >
                  {id}
                </button>
              ) : (
                id
              )}
            </span>
          ))}
        </li>
      ))}
    </ul>
  );
}

/** At the top of the draft: what the user has to add before the tickets can start, and
 * **Check again**, which reads the repository without planning again. */
export function MissingFiles({
  files,
  checking,
  onCheck,
  onOpen,
}: {
  files: Missing;
  checking: boolean;
  onCheck: () => void;
  onOpen: (id: string) => void;
}) {
  if (files.length === 0) {
    return null;
  }
  return (
    <div className="my-2 rounded-md border border-warning bg-surface p-3">
      <p className="font-semibold">
        {files.length === 1
          ? "A file the tickets read isn't ready"
          : `${String(files.length)} files the tickets read aren't ready`}
      </p>
      <MissingFileList files={files} onOpen={onOpen} />
      <p className="mt-2">Add the file and commit it, then check again.</p>
      <Button
        variant="outline"
        size="sm"
        className="mt-2"
        aria-busy={checking}
        onClick={onCheck}
      >
        <RefreshCw aria-hidden />
        {checking ? "Checking…" : "Check again"}
      </Button>
    </div>
  );
}
