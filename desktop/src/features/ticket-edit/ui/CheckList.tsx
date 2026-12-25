import type { ReactNode } from "react";

/** A scrolling list of checkboxes, each with its id and a line about it. */
export function CheckList({
  rows,
}: {
  rows: readonly {
    key: string;
    label: ReactNode;
    detail: string;
    checked: boolean;
    onChange: (checked: boolean) => void;
  }[];
}) {
  return (
    <ul className="flex max-h-40 flex-col gap-1 overflow-auto rounded-md border p-2">
      {rows.map((row) => (
        <li key={row.key}>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={row.checked}
              onChange={(event) => {
                row.onChange(event.target.checked);
              }}
            />
            {row.label}
            <span className="truncate">{row.detail}</span>
          </label>
        </li>
      ))}
    </ul>
  );
}

export function CheckId({ children }: { children: string }) {
  return <span className="font-mono text-xs">{children}</span>;
}
