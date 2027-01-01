/** A SpoolHQ project: its spec, settings and repository. */
export {
  COALESCE_MS,
  forgetProjectEvents,
  useProjectEvents,
  type EventSource,
} from "./model/events";
export {
  useProject,
  useProjects,
  type ProjectDetail,
  type ProjectSummary,
} from "./model/queries";
export {
  CONFIRM_FIRST,
  FINISH_MOVE_FIRST,
  useProjectBlocker,
  useConfirmCommands,
  type Confirmation,
} from "./model/confirmation";
export {
  CONTEXT_POLL_MS,
  DESCRIBE_STEPS,
  useCancelDescription,
  useConfirmContext,
  useContextView,
  useStartDescription,
  type ContextView,
  type DescribeJob,
} from "./model/context";
export {
  loadSpec,
  saveSpec,
  SPEC_FILE,
  useSpec,
  type SpecFile,
} from "./model/spec";
export {
  loadSettings,
  saveSettings,
  useProjectSettings,
  type SettingsFile,
} from "./model/settings";
export { deliveryOf, githubRepo, type MergePreset } from "./model/delivery";
export {
  PLAN_GONE,
  projectState,
  settingsErrorLine,
  type ProjectState,
  type ProjectStatusKind,
} from "./model/status";
export { DeliveryLine } from "./ui/DeliveryLine";
export { ProjectStatus, UnattendedBadge } from "./ui/ProjectStatus";
