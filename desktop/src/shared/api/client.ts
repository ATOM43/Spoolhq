/**
 * Typed client for the local daemon.
 *
 * Requests go through the Rust commands `daemon_info` and `daemon_get`, which add the
 * bearer token, so the token never reaches the webview. Every failure is thrown as a
 * {@link DaemonError}.
 */
import { invoke } from "@tauri-apps/api/core";

import { DaemonError } from "./errors";

/** What the app did about the daemon at launch (Rust `sidecar.rs`). */
export type LaunchState =
  | { state: "checking" | "external" | "starting" | "started" }
  | { state: "port_in_use"; port: number; configPath: string }
  | { state: "failed"; logDir: string; message: string };

export interface DaemonInfo {
  port: number;
  tokenPresent: boolean;
  tokenPath: string;
  launch: LaunchState;
}

export interface Health {
  status: "ok";
}

export interface Version {
  version: string;
}

type RawLaunchState =
  | { state: "checking" | "external" | "starting" | "started" }
  | { state: "port_in_use"; port: number; config_path: string }
  | { state: "failed"; log_dir: string; message: string };

interface RawDaemonInfo {
  port: number;
  token_present: boolean;
  token_path: string;
  launch: RawLaunchState;
}

function toLaunchState(raw: RawLaunchState): LaunchState {
  switch (raw.state) {
    case "port_in_use":
      return { state: raw.state, port: raw.port, configPath: raw.config_path };
    case "failed":
      return { state: raw.state, logDir: raw.log_dir, message: raw.message };
    default:
      return { state: raw.state };
  }
}

export interface DaemonReply {
  status: number;
  body: string;
  /** The ETag header, if the daemon sent one. */
  etag?: string | null;
}

/** The port the daemon should be on and whether a token file exists. */
export async function getDaemonInfo(): Promise<DaemonInfo> {
  const raw = await call<RawDaemonInfo>("daemon_info");
  return {
    port: raw.port,
    tokenPresent: raw.token_present,
    tokenPath: raw.token_path,
    launch: toLaunchState(raw.launch),
  };
}

/**
 * Quit the app as the tray's Quit does (Rust `tray.rs`): a daemon the app started is
 * shut down, after a native confirm if a run is going. For desktops without a tray.
 */
export async function quitApp(): Promise<void> {
  await invoke("app_quit");
}

/** `GET /api/health`: needs no token, so it tells whether the daemon is up. */
export async function getHealth(): Promise<Health> {
  const body = await get("/api/health", false);
  if (!isRecord(body) || body.status !== "ok") {
    throw invalid('expected {"status": "ok"}');
  }
  return { status: "ok" };
}

/** `GET /api/version`: needs the token. */
export async function getVersion(): Promise<Version> {
  const body = await get("/api/version", true);
  if (!isRecord(body) || typeof body.version !== "string") {
    throw invalid('expected {"version": "<string>"}');
  }
  return { version: body.version };
}

async function get(path: string, authenticated: boolean): Promise<unknown> {
  const reply = await call<DaemonReply>("daemon_get", { path, authenticated });
  const error = replyError(reply);
  if (error) {
    throw error;
  }
  try {
    return JSON.parse(reply.body) as unknown;
  } catch {
    throw invalid("the body is not JSON");
  }
}

/** The error a non-2xx reply stands for, or null for a 2xx one. */
export function replyError(reply: DaemonReply): DaemonError | null {
  if (reply.status >= 200 && reply.status < 300) {
    return null;
  }
  if (reply.status === 401) {
    return new DaemonError({ kind: "unauthorized" });
  }
  const error = apiError(reply.body);
  if (reply.status === 400 && (!error || error.code === "bad_host")) {
    return new DaemonError({ kind: "bad_host" });
  }
  if (!error) {
    return new DaemonError({ kind: "http", status: reply.status });
  }
  return new DaemonError({
    kind: "api",
    status: reply.status,
    code: text(error.code),
    message: text(error.message),
    field: typeof error.field === "string" ? error.field : null,
    etag: typeof error.etag === "string" ? error.etag : null,
    current: error.current ?? null,
    ...(error.problems ? { problems: error.problems } : {}),
  });
}

function apiError(body: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(body);
    if (isRecord(parsed) && isRecord(parsed.error)) {
      return parsed.error;
    }
  } catch {
    // Not JSON: no API error.
  }
  return null;
}

export async function call<T>(
  command: string,
  args?: Record<string, unknown>,
): Promise<T> {
  try {
    return await invoke<T>(command, args);
  } catch (error) {
    throw fromCommandError(error);
  }
}

/** Map a rejected `invoke` (a serialised Rust `DaemonError`, or anything else). */
export function fromCommandError(error: unknown): DaemonError {
  if (error instanceof DaemonError) {
    return error;
  }
  if (isRecord(error)) {
    switch (error.kind) {
      case "not_running":
        return new DaemonError({
          kind: "not_running",
          port: typeof error.port === "number" ? error.port : null,
          message: typeof error.message === "string" ? error.message : "",
        });
      case "token_missing":
        return new DaemonError({
          kind: "token_missing",
          tokenPath: typeof error.path === "string" ? error.path : "",
        });
      case "config":
        return new DaemonError({
          kind: "config",
          message: text(error.message),
        });
      case "invalid_request":
        return new DaemonError({
          kind: "internal",
          message: text(error.message),
        });
    }
  }
  return new DaemonError({
    kind: "internal",
    message: error instanceof Error ? error.message : text(error),
  });
}

function invalid(message: string): DaemonError {
  return new DaemonError({ kind: "invalid_response", message });
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(value: unknown): string {
  return typeof value === "string" ? value : String(value);
}
