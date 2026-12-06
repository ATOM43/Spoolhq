/**
 * Why a role's endpoint can't be used, word for word as the daemon refuses the run
 * (`services/endpoints/resolve.py`, T84), so Settings and a refused run say the same.
 */
import { ENDPOINT_BACKEND } from "./agents-form";

export function missingText(name: string): string {
  return `endpoint '${name}' is not defined on this machine; define it in Settings → Agents on this machine`;
}

export function chatText(name: string): string {
  return `endpoint '${name}' uses wire API chat, but Codex accepts responses only; change the endpoint to responses or pick another backend`;
}

export function backendText(backend: string, name: string): string {
  return `backend '${backend}' can't use custom endpoint '${name}'; only ${ENDPOINT_BACKEND} can`;
}
