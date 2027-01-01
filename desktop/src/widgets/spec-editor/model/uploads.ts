import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { addUiReference, base64, MAX_IMAGE_BYTES } from "@/entities/plan";
import { DaemonError, queryKeys } from "@/shared/api";

export interface Upload {
  id: number;
  file: File;
  state: "waiting" | "adding" | "added" | "failed";
  error: string | null;
  /** It failed because an image of that name is there. */
  exists: boolean;
}

/** Adds files one after the other, since each is a commit; one that fails stops no other. */
export function useUploads(project: string) {
  const queryClient = useQueryClient();
  const [uploads, setUploads] = useState<readonly Upload[]>([]);
  const queue = useRef(Promise.resolve());
  const lastId = useRef(0);

  const change = (id: number, changes: Partial<Upload>) => {
    setUploads((all) =>
      all.map((u) => (u.id === id ? { ...u, ...changes } : u)),
    );
  };
  const send = async ({ id, file }: Upload, replace: boolean) => {
    change(id, { state: "adding" });
    try {
      if (file.size > MAX_IMAGE_BYTES) {
        throw new Error("the image is over 5 MB");
      }
      await addUiReference(project, file.name, {
        content: await base64(file),
        replace,
      });
      change(id, { state: "added" });
    } catch (failure) {
      change(id, {
        state: "failed",
        error: failure instanceof Error ? failure.message : String(failure),
        exists:
          failure instanceof DaemonError &&
          failure.detail.kind === "api" &&
          failure.detail.code === "already_exists",
      });
    }
    // The images, and the plan's problems and commits that depend on them.
    await queryClient.invalidateQueries({
      queryKey: queryKeys.tickets(project),
    });
  };
  const enqueue = (upload: Upload, replace: boolean) => {
    queue.current = queue.current.then(() => send(upload, replace));
  };

  return {
    uploads,
    add: (files: readonly File[]) => {
      const added = files.map((file): Upload => {
        lastId.current += 1;
        return {
          id: lastId.current,
          file,
          state: "waiting",
          error: null,
          exists: false,
        };
      });
      setUploads((all) => [
        ...all.filter((u) => u.state !== "added"),
        ...added,
      ]);
      for (const upload of added) {
        enqueue(upload, false);
      }
    },
    replace: (upload: Upload) => {
      change(upload.id, { state: "waiting", error: null, exists: false });
      enqueue(upload, true);
    },
    dismiss: (id: number) => {
      setUploads((all) => all.filter((u) => u.id !== id));
    },
  };
}
