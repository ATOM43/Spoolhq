import { useCallback, useEffect, useState } from "react";

import type { SpecFile } from "@/entities/project";
import { DaemonError } from "@/shared/api";

export const AUTOSAVE_MS = 1000;

export type SaveState = "saved" | "saving" | "unsaved" | "conflict" | "error";

/** The disk version a 412 sent back, or null if `error` isn't an edit conflict. */
function conflictOf(error: unknown): SpecFile | null {
  if (!(error instanceof DaemonError) || error.detail.kind !== "api") {
    return null;
  }
  const { status, etag, current } = error.detail;
  if (status !== 412 || etag === null) {
    return null;
  }
  const content =
    typeof current === "object" && current !== null && "content" in current
      ? String(current.content)
      : "";
  return { content, etag };
}

export type Draft = ReturnType<typeof useAutosave>;

/**
 * A text file being edited, saved with `If-Match` 1 s after typing stops (or now with
 * `saveNow`). A 412 sets `conflict` and stops saving: only `reload` or `keepMine` (an
 * explicit click) moves on, so nothing is overwritten silently. A newer `loaded` version
 * replaces the text only while nothing is unsaved.
 */
export function useAutosave({
  loaded,
  save: put,
  onDisk,
  onFailed,
}: {
  loaded: SpecFile;
  /** Saves the text over the version `etag`; resolves to the new ETag. */
  save: (content: string, etag: string) => Promise<string>;
  /** What the file holds now, after a save (`saved`) or a reload. Keep it stable. */
  onDisk: (file: SpecFile, saved: boolean) => void;
  /** A save was refused for another reason than a conflict. Keep it stable. */
  onFailed?: () => void;
}) {
  const [text, setText] = useState(loaded.content);
  const [saved, setSaved] = useState(loaded);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState<SpecFile | null>(null);
  const [seen, setSeen] = useState(loaded.etag);
  const dirty = text !== saved.content;
  if (loaded.etag !== seen) {
    setSeen(loaded.etag);
    if (!dirty && !saving && conflict === null) {
      setText(loaded.content);
      setSaved(loaded);
    }
  }

  const save = useCallback(
    async (etag: string) => {
      const content = text;
      setSaving(true);
      setError(null);
      try {
        const next = { content, etag: await put(content, etag) };
        setSaved(next);
        onDisk(next, true);
      } catch (failure) {
        const disk = conflictOf(failure);
        if (disk) {
          setConflict(disk);
        } else {
          setError(
            failure instanceof Error ? failure.message : String(failure),
          );
          onFailed?.();
        }
      } finally {
        setSaving(false);
      }
    },
    [onDisk, onFailed, put, text],
  );

  const idle = dirty && !saving && conflict === null && error === null;
  useEffect(() => {
    if (!idle) {
      return;
    }
    const timer = setTimeout(() => void save(saved.etag), AUTOSAVE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [idle, save, saved.etag]);

  const state: SaveState =
    conflict !== null
      ? "conflict"
      : saving
        ? "saving"
        : error !== null
          ? "error"
          : dirty
            ? "unsaved"
            : "saved";

  return {
    text,
    state,
    /** Of the text as it was last saved or loaded. */
    etag: saved.etag,
    error,
    conflict,
    setText: (value: string) => {
      setText(value);
      setError(null); // a new edit tries again
    },
    saveNow: () => {
      if (dirty && !saving && conflict === null) {
        void save(saved.etag);
      }
    },
    /** Another call than a save was refused with a 412: the same conflict. False, and
     * nothing happens, for any other error. */
    conflictFrom: (failure: unknown): boolean => {
      const disk = conflictOf(failure);
      if (disk) {
        setConflict(disk);
      }
      return disk !== null;
    },
    /** Take the disk version and drop the local edits. */
    reload: () => {
      if (conflict !== null) {
        setText(conflict.content);
        setSaved(conflict);
        setConflict(null);
        onDisk(conflict, false);
      }
    },
    /** Save the local text over the disk version the conflict reported. */
    keepMine: () => {
      if (conflict !== null) {
        setConflict(null);
        void save(conflict.etag);
      }
    },
  };
}
