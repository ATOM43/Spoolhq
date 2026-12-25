import { useId, useState } from "react";

import { useUiScreens } from "@/entities/plan";
import { Button, describedBy } from "@/shared/ui";

import { toggled } from "../model/form";
import { CheckId, CheckList } from "./CheckList";

/**
 * The parts of the UI spec a ticket builds or changes: the app shell and its screens. A
 * screen the spec doesn't have stays listed, so it can be unticked. Hidden in a project
 * without a UI spec, unless the ticket names something.
 */
export function ScreensField({
  project,
  screens,
  uiShell,
  error,
  onScreensChange,
  onUiShellChange,
}: {
  project: string;
  screens: readonly string[];
  uiShell: boolean;
  error: string | null;
  onScreensChange: (screens: string[]) => void;
  onUiShellChange: (uiShell: boolean) => void;
}) {
  const id = useId();
  const found = useUiScreens(project);
  const named = uiShell || screens.length > 0;
  // Unticking the last one mustn't take the field away under the pointer.
  const [had] = useState(named);
  const known = found.data?.screens ?? [];
  const reason = found.data?.reason ?? null;
  const usable = found.data !== undefined && reason === null;
  if (
    reason !== null &&
    reason.code !== "unreadable" &&
    !(named || had || error)
  ) {
    return null;
  }

  const row = (screen: string, detail: string) => ({
    key: screen,
    label: <CheckId>{screen}</CheckId>,
    detail,
    checked: screens.includes(screen),
    onChange: (on: boolean) => {
      onScreensChange(toggled(screens, screen, on));
    },
  });
  // Only a spec that was read can say that it lacks a screen.
  const missing =
    found.data === undefined || reason?.code === "unreadable"
      ? ""
      : "Not in the UI spec";
  const rows = [
    ...(usable || uiShell
      ? [
          {
            key: "App shell", // no screen id: those have no spaces
            label: <span className="shrink-0">App shell</span>,
            detail: "Header, navigation and layout",
            checked: uiShell,
            onChange: onUiShellChange,
          },
        ]
      : []),
    ...known.map((screen) => row(screen.id, screen.route ?? "No route")),
    ...screens
      .filter((name) => !known.some((screen) => screen.id === name))
      .map((name) => row(name, missing)),
  ];

  return (
    <fieldset
      className="flex flex-col gap-1.5"
      aria-describedby={`${describedBy(`${id}-hint`)} ${describedBy(id)}`}
    >
      <legend className="mb-1.5 text-sm font-medium">Screens</legend>
      <div
        id={describedBy(`${id}-hint`)}
        className="text-sm break-words text-ink-muted"
      >
        {found.isPending ? (
          <p>Loading the screens…</p>
        ) : found.data === undefined ? (
          <p>
            Couldn't load the screens: {found.error.message}{" "}
            <Button
              type="button"
              variant="link"
              size="sm"
              className="px-0"
              onClick={() => {
                void found.refetch();
              }}
            >
              Try again
            </Button>
          </p>
        ) : (
          <p>
            {reason?.message ??
              "The agent gets the UI spec of the screens you tick. A new page isn't listed; describe it in Scope."}
          </p>
        )}
      </div>
      {rows.length > 0 ? <CheckList rows={rows} /> : null}
      {error ? (
        <p
          id={describedBy(id)}
          role="alert"
          className="text-sm break-words text-danger"
        >
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
