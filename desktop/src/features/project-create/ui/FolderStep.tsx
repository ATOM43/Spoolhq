import { useMutation } from "@tanstack/react-query";
import { FolderOpen, Info, LoaderCircle, Plus } from "lucide-react";
import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { Link } from "react-router";

import { pickFolder } from "@/shared/api";
import {
  Button,
  CopyCommand,
  describedBy,
  Field,
  Input,
  ReasonButton,
} from "@/shared/ui";

import { inspectFolder, lookError, type Folder } from "../model/api";
import { NEW_PROJECT, startFor, type Start } from "../model/form";

const COMMANDS = 'git init\ngit add .\ngit commit -m "Initial commit"';

export function Looking() {
  return (
    <p role="status" className="flex items-center gap-2 text-sm text-ink-muted">
      <LoaderCircle aria-hidden className="size-4 animate-spin" />
      Looking at the folder…
    </p>
  );
}

/** The first step: a folder is looked at as soon as it is chosen, and decides what is next. */
export function FolderStep({
  folder: before,
  onStart,
  onProject,
  onClose,
}: {
  /** What was chosen before "Back". */
  folder: string;
  onStart: (start: Start, folder: string) => void;
  /** SpoolHQ has this one project on the folder already. */
  onProject: (name: string) => void;
  onClose: () => void;
}) {
  const [folder, setFolder] = useState(before);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    input.current?.focus();
  }, []);
  // Only the newest look answers: another `mutate`, `reset` or leaving the step drops the rest.
  const look = useMutation({ mutationFn: inspectFolder });
  const choose = (path: string) => {
    setFolder(path);
    look.mutate(path, {
      onSuccess: (found) => {
        const start = startFor(found);
        const [name, ...others] = found.projects;
        if (start) {
          onStart(start, path);
        } else if (name !== undefined && others.length === 0) {
          onProject(name);
        }
      },
    });
  };
  const browse = async () => {
    const picked = await pickFolder("Choose a folder");
    if (picked !== null) {
      choose(picked);
    }
  };
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (folder.trim() !== "") {
      choose(folder.trim());
    }
  };
  const error = lookError(look.error);
  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-5">
      <Field
        id="open-folder"
        label="Folder"
        hint="An empty folder, or a repository with or without a SpoolHQ plan"
        error={error}
      >
        <div className="flex gap-2">
          <Input
            id="open-folder"
            ref={input}
            value={folder}
            className="font-mono"
            autoComplete="off"
            spellCheck={false}
            aria-describedby={describedBy("open-folder")}
            aria-invalid={error !== null}
            onChange={(event) => {
              setFolder(event.target.value);
              look.reset(); // the answer was about another folder
            }}
          />
          <Button type="button" variant="outline" onClick={() => void browse()}>
            <FolderOpen aria-hidden />
            Browse…
          </Button>
        </div>
      </Field>
      {look.isPending ? <Looking /> : null}
      {look.data ? (
        <Answer
          found={look.data}
          onRoot={(root) => {
            input.current?.focus(); // this answer's button goes away
            choose(root);
          }}
          onClose={onClose}
        />
      ) : null}
      <div className="-mx-6 -mb-6 flex items-center gap-2 border-t px-6 py-3">
        <Button
          type="button"
          variant="ghost"
          className="mr-auto"
          onClick={() => {
            onStart(NEW_PROJECT, folder);
          }}
        >
          <Plus aria-hidden />
          Start a new project
        </Button>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <ReasonButton
          type="submit"
          reason={folder.trim() === "" ? "Choose a folder" : null}
        >
          {look.data?.kind === "no_git" ? "Check again" : "Continue"}
        </ReasonButton>
      </div>
    </form>
  );
}

/** The answers that lead to no form. The folder's texts are plain text. */
function Answer({
  found: { kind, projects, root },
  onRoot,
  onClose,
}: {
  found: Folder;
  onRoot: (path: string) => void;
  onClose: () => void;
}) {
  if (kind === "no_git") {
    return (
      <Notice text="This folder has no commit yet. SpoolHQ needs one to start from.">
        <CopyCommand command={COMMANDS} />
      </Notice>
    );
  }
  if (kind === "inside" && root !== null) {
    return (
      <Notice text={`This folder is part of the repository ${root}`}>
        <Button
          type="button"
          variant="outline"
          className="h-auto min-h-9 self-start wrap-anywhere whitespace-normal"
          onClick={() => {
            onRoot(root);
          }}
        >
          Open {root}
        </Button>
      </Notice>
    );
  }
  if (kind === "project" && projects.length > 1) {
    return (
      <Notice text="SpoolHQ already has projects on this folder">
        <ul className="flex flex-col gap-1">
          {projects.map((name) => (
            <li key={name}>
              <Link
                to={`/p/${name}`}
                onClick={onClose}
                className="rounded-sm font-mono text-accent underline outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50"
              >
                {name}
              </Link>
            </li>
          ))}
        </ul>
      </Notice>
    );
  }
  return null;
}

function Notice({
  text,
  children,
}: {
  text: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p role="status" className="flex items-start gap-2">
        <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
        <span className="min-w-0 wrap-anywhere">{text}</span>
      </p>
      {children}
    </div>
  );
}
