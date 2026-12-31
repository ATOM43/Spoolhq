import { useQueryClient } from "@tanstack/react-query";
import { FolderOpen } from "lucide-react";
import { useCallback, useState } from "react";
import { useNavigate } from "react-router";

import { queryKeys } from "@/shared/api";
import { Button, Dialog, showToast } from "@/shared/ui";

import type { Job } from "../model/api";
import { startFor, type Start } from "../model/form";
import { FolderStep } from "./FolderStep";
import { ProjectForm } from "./ProjectForm";

export const CREATED_TOAST = "Project created — write your spec next";
export const OPENED_TOAST = "Project opened";

/** The Open project button and its dialog: a folder first, then what the folder leads to. */
export function OpenProjectButton() {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [folder, setFolder] = useState("");
  const [start, setStart] = useState<Start | null>(null);
  const [typedName, setTypedName] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const close = useCallback(() => {
    setOpen(false);
    setBusy(false);
    setFolder("");
    setStart(null);
    setTypedName("");
  }, []);
  const created = useCallback(
    ({ project, source }: Job) => {
      close();
      void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
      const opened = source === "plan";
      void navigate(`/p/${project}?tab=${opened ? "tickets" : "spec"}`);
      showToast(opened ? OPENED_TOAST : CREATED_TOAST);
    },
    [close, navigate, queryClient],
  );

  return (
    <>
      <Button
        onClick={() => {
          setOpen(true);
        }}
      >
        <FolderOpen aria-hidden />
        Open project
      </Button>
      <Dialog
        open={open}
        onClose={close}
        closable={!busy}
        title="Open project"
        className="max-h-[calc(100vh-2rem)] max-w-[560px] overflow-y-auto"
      >
        {start === null ? (
          <FolderStep
            folder={folder}
            onStart={(next, chosen) => {
              setFolder(chosen);
              setStart(next);
            }}
            onProject={(name) => {
              close();
              void navigate(`/p/${name}`);
            }}
            onClose={close}
          />
        ) : (
          <ProjectForm
            key={start.source}
            start={start}
            typedName={typedName}
            onBack={(typed) => {
              setTypedName(typed);
              setStart(null);
            }}
            onAgain={(found) => {
              setStart(startFor(found));
            }}
            onClose={close}
            onBusy={setBusy}
            onCreated={created}
          />
        )}
      </Dialog>
    </>
  );
}
