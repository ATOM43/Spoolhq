/** What a command printed, to open. Untrusted, so it is plain text. */
export function CheckOutput({ of, output }: { of: string; output: string }) {
  return output === "" ? null : (
    <details className="w-full text-sm">
      <summary className="cursor-pointer rounded-md outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50">
        Output of {of}
      </summary>
      <pre
        tabIndex={0}
        className="mt-1 max-h-[calc(12lh+1rem)] overflow-auto rounded-md border bg-surface p-2 font-mono text-xs wrap-anywhere whitespace-pre-wrap"
      >
        {output}
      </pre>
    </details>
  );
}
