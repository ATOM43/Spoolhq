/** D2 · Settings: agent backends, write-only secrets, daemon settings. */
export { SettingsDialog } from "./ui/SettingsDialog";
export { OpenSettingsLink } from "./ui/OpenSettingsLink";
export { openSettings } from "./model/open";
export { SET_UP_FIRST, useAgentBlocker } from "./model/queries";
export {
  setContextWindow,
  useEndpoints,
  useRefreshEndpoints,
  type Endpoint,
} from "./model/endpoints";
