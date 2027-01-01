import { useProject } from "@/entities/project";
import { Button } from "@/shared/ui";

import { useProjectAgentBlocker } from "../model/defaults";
import { openProjectSettings, openSettings } from "../model/open";
import { SET_UP_FIRST } from "../model/queries";

/** The link that goes with a disabled button's `reason`: the app's settings while no agent
 * is set up at all, the project's while its own agents can't start; nothing for others. */
export function OpenSettingsLink({
  reason,
  project,
}: {
  reason: string | null;
  project?: string;
}) {
  if (reason === SET_UP_FIRST) {
    return (
      <Link
        text="Open Settings"
        onClick={() => {
          openSettings("agents");
        }}
      />
    );
  }
  return project !== undefined && reason !== null ? (
    <ProjectLink project={project} reason={reason} />
  ) : null;
}

function ProjectLink({ project, reason }: { project: string; reason: string }) {
  const problem = useProjectAgentBlocker(project);
  if (useProject(project).data?.setup_refusal === reason) {
    return <Link text="Open Settings" onClick={openProjectSettings} />;
  }
  return problem === reason ? (
    <Link text="Open agent settings" onClick={openProjectSettings} />
  ) : null;
}

function Link({ text, onClick }: { text: string; onClick: () => void }) {
  return (
    <Button variant="link" size="sm" className="px-0" onClick={onClick}>
      {text}
    </Button>
  );
}
