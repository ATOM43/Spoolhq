import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleX,
  Clock,
  ImagePlus,
  Images,
  LoaderCircle,
  Trash2,
} from "lucide-react";
import { useId, useRef, useState } from "react";

import {
  describeUiReference,
  removeUiReference,
  type UiReference,
} from "@/entities/plan";
import { queryKeys, type Schemas } from "@/shared/api";
import { cn } from "@/shared/lib";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Field,
  Input,
  describedBy,
} from "@/shared/ui";

import { useUploads, type Upload } from "../model/uploads";

const VIEWS = {
  "": "Not set",
  current: "How it looks now",
  target: "How it should look",
} as const;
const NOTE_MAX = 200;

function formatSize(bytes: number): string {
  return bytes < 1024 * 1024
    ? `${String(Math.ceil(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** The screenshots and sketches for the design run. Names and notes are untrusted text;
 * no previews, since the CSP allows no image but the app's own. */
export function ReferenceImages({
  project,
  found,
}: {
  project: string;
  found: Schemas["UiReferences"];
}) {
  const { uploads, add, replace, dismiss } = useUploads(project);
  const picker = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const addButton = (
    <Button
      variant="outline"
      size="sm"
      onClick={() => {
        picker.current?.click();
      }}
    >
      <ImagePlus aria-hidden />
      Add images
    </Button>
  );
  const empty = found.images.length === 0;

  return (
    <section
      aria-label="Images"
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          setOver(false);
        }
      }}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        add([...event.dataTransfer.files]);
      }}
      className={cn(
        "flex flex-col gap-3 px-6 py-4 text-sm",
        over && "bg-accent/10",
      )}
    >
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">Images</h3>
          <p className="text-ink-muted">
            Images are committed to the repository.
          </p>
        </div>
        {empty ? null : addButton}
        <input
          ref={picker}
          type="file"
          multiple
          accept=".png,.jpg,.jpeg,image/png,image/jpeg"
          aria-label="Images to add"
          tabIndex={-1}
          className="sr-only"
          onChange={(event) => {
            add([...(event.target.files ?? [])]);
            event.target.value = ""; // the same file can be picked again
          }}
        />
      </div>
      {uploads.length > 0 ? (
        <ul aria-label="Adding images" className="flex flex-col gap-1">
          {uploads.map((upload) => (
            <UploadLine
              key={upload.id}
              upload={upload}
              onReplace={() => {
                replace(upload);
              }}
              onDismiss={() => {
                dismiss(upload.id);
              }}
            />
          ))}
        </ul>
      ) : null}
      {empty ? (
        <EmptyState
          icon={<Images aria-hidden />}
          title="No images"
          description="Add screenshots or sketches of the screens you want. They're optional."
          action={addButton}
        />
      ) : (
        <ul
          aria-label="Reference images"
          className="flex flex-col divide-y rounded-md border"
        >
          {found.images.map((image) => (
            <ImageRow key={image.name} project={project} image={image} />
          ))}
        </ul>
      )}
      {found.skipped.length > 0 ? (
        <div className="text-ink-muted">
          <p>Files in {found.folder} that SpoolHQ leaves out:</p>
          <ul aria-label="Skipped files">
            {found.skipped.map((file) => (
              <li key={file.name} className="break-all">
                {file.name}: {file.reason}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

const UPLOAD_LOOK = {
  waiting: { icon: <Clock className="text-ink-muted" />, label: "Waiting" },
  adding: {
    icon: <LoaderCircle className="text-accent motion-safe:animate-spin" />,
    label: "Adding…",
  },
  added: { icon: <CircleCheck className="text-success" />, label: "Added" },
  failed: { icon: <CircleX className="text-danger" />, label: "Not added" },
} as const;

function UploadLine({
  upload,
  onReplace,
  onDismiss,
}: {
  upload: Upload;
  onReplace: () => void;
  onDismiss: () => void;
}) {
  const look = UPLOAD_LOOK[upload.state];
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span
        role="status"
        className="flex items-center gap-1.5 [&_svg]:size-4 [&_svg]:shrink-0"
      >
        <span aria-hidden>{look.icon}</span>
        {look.label}
      </span>
      <span className="min-w-0 break-all">{upload.file.name}</span>
      {upload.error !== null ? (
        <span role="alert" className="min-w-0 break-words text-danger">
          {upload.error}
        </span>
      ) : null}
      {upload.exists ? (
        <Button variant="outline" size="sm" onClick={onReplace}>
          Replace
        </Button>
      ) : null}
      {upload.state === "failed" ? (
        <Button variant="ghost" size="sm" onClick={onDismiss}>
          Dismiss
        </Button>
      ) : null}
    </li>
  );
}

function useAbout(project: string, name: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (changes: Schemas["ImageAbout"]) =>
      describeUiReference(project, name, changes),
    onSettled: () =>
      queryClient.invalidateQueries({
        queryKey: queryKeys.uiReferences(project),
      }),
  });
}

function ImageRow({ project, image }: { project: string; image: UiReference }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [note, setNote] = useState(image.note ?? "");
  const [asking, setAsking] = useState(false);
  // Two, so that an error of one isn't lost when the other is saved next.
  const savedNote = useAbout(project, image.name);
  const savedView = useAbout(project, image.name);
  const remove = useMutation({
    mutationFn: () => removeUiReference(project, image.name),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: queryKeys.tickets(project) }),
  });
  const saveNote = () => {
    if (note.trim() !== (image.note ?? "")) {
      savedNote.mutate({ note });
    }
  };
  return (
    <li
      aria-label={image.name}
      className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-2 p-3"
    >
      <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1">
        <span className="min-w-0 font-medium break-all">{image.name}</span>
        <span className="text-ink-muted">{formatSize(image.size)}</span>
        <span className="flex items-center gap-1.5 text-ink-muted [&_svg]:size-4">
          {image.committed ? (
            <CircleCheck aria-hidden className="text-success" />
          ) : (
            <CircleDashed aria-hidden />
          )}
          {image.committed ? "Committed" : "Not committed yet"}
        </span>
      </div>
      <Button
        variant="ghost"
        size="sm"
        aria-label={`Remove ${image.name}`}
        disabled={remove.isPending}
        onClick={() => {
          setAsking(true);
        }}
      >
        <Trash2 aria-hidden />
        {remove.isPending ? "Removing…" : "Remove"}
      </Button>
      {image.problem !== null ? (
        <p className="col-span-2 flex items-center gap-2 break-words text-danger">
          <CircleAlert aria-hidden className="size-4 shrink-0" />
          Planning can't start with this file: {image.problem}. Remove it.
        </p>
      ) : null}
      {remove.isError ? (
        <p role="alert" className="col-span-2 break-words text-danger">
          Couldn't remove it: {remove.error.message}
        </p>
      ) : null}
      <div className="col-span-2 grid grid-cols-[minmax(0,1fr)_14rem] gap-4">
        <Field
          id={`${id}-note`}
          label="What it shows"
          hint={
            savedNote.isPending
              ? "Saving…"
              : savedNote.isSuccess
                ? "Saved"
                : undefined
          }
          error={
            savedNote.isError
              ? `Couldn't save: ${savedNote.error.message}`
              : null
          }
        >
          <Input
            id={`${id}-note`}
            value={note}
            maxLength={NOTE_MAX}
            placeholder="The start page with the project list"
            aria-describedby={describedBy(`${id}-note`)}
            aria-invalid={savedNote.isError}
            onChange={(event) => {
              setNote(event.target.value);
            }}
            onBlur={saveNote}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                saveNote();
              }
            }}
          />
        </Field>
        <Field
          id={`${id}-view`}
          label="Now or planned"
          error={
            savedView.isError
              ? `Couldn't save: ${savedView.error.message}`
              : null
          }
        >
          <select
            id={`${id}-view`}
            aria-describedby={describedBy(`${id}-view`)}
            aria-invalid={savedView.isError}
            className="h-9 rounded-md border bg-surface px-2 text-sm"
            value={
              savedView.isPending
                ? (savedView.variables.view ?? "")
                : (image.view ?? "")
            }
            onChange={(event) => {
              const view = event.target.value as keyof typeof VIEWS;
              savedView.mutate({ view: view === "" ? null : view });
            }}
          >
            {Object.entries(VIEWS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <ConfirmDialog
        open={asking}
        title={`Remove ${image.name}?`}
        consequence={
          image.committed
            ? "SpoolHQ removes the image from the repository with a commit. It stays in the history."
            : "The file was never committed, so it can't be brought back."
        }
        action="Remove image"
        destructive
        onCancel={() => {
          setAsking(false);
        }}
        onConfirm={() => {
          setAsking(false);
          remove.mutate();
        }}
      />
    </li>
  );
}
