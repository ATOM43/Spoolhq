import { useQuery } from "@tanstack/react-query";

import { api, body, queryKeys, type Schemas } from "@/shared/api";

export type UiReference = Schemas["UiReferenceView"];

export interface UiText {
  content: string;
  etag: string;
  /** Why it can't be edited now. */
  readOnly: string | null;
}

/** An error in `UI.md` with its line, which most messages name themselves. */
export const uiProblemText = ({
  line,
  message,
}: Schemas["UiSpecProblem"]): string =>
  message.includes(`line ${String(line)}: `)
    ? message
    : `Line ${String(line)}: ${message}`;

/** `UI.md` as stored; an error (404) without one. A design run can rewrite it, so unlike
 * the task's spec it is read again. */
export function useUiText(project: string) {
  return useQuery({
    queryKey: queryKeys.uiText(project),
    queryFn: async (): Promise<UiText> => {
      const { data, response } = await api.GET(
        "/api/projects/{name}/plan/ui-spec/text",
        { params: { path: { name: project } } },
      );
      return {
        content: data?.content ?? "",
        etag: response.headers.get("ETag") ?? "",
        readOnly: data?.read_only ?? null,
      };
    },
    retry: false,
  });
}

/** `PUT …/plan/ui-spec/text`; resolves to the new ETag, rejects 412 on a conflict. */
export async function saveUiText(
  project: string,
  content: string,
  etag: string,
): Promise<string> {
  const { response } = await api.PUT("/api/projects/{name}/plan/ui-spec/text", {
    params: { path: { name: project }, header: { "if-match": etag } },
    body: { content },
  });
  return response.headers.get("ETag") ?? "";
}

export function useUiReferences(project: string) {
  return useQuery({
    queryKey: queryKeys.uiReferences(project),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/ui-references", {
          params: { path: { name: project } },
        }),
      ),
    retry: false,
  });
}

/** The screens a ticket may name, or why there are none. */
export function useUiScreens(project: string) {
  return useQuery({
    queryKey: queryKeys.uiScreens(project),
    queryFn: () =>
      body(
        api.GET("/api/projects/{name}/ui-screens", {
          params: { path: { name: project } },
        }),
      ),
    retry: false,
  });
}

/** The name goes into the query, with every reserved character encoded: the Rust bridge
 * passes no encoded path, and in a query only `-_.~=&%` besides letters and digits. */
const named = (project: string, file_name: string) => ({
  params: { path: { name: project }, query: { file_name } },
  querySerializer: () =>
    `file_name=${encodeURIComponent(file_name).replace(
      /[!'()*]/g,
      (char) => `%${char.charCodeAt(0).toString(16)}`,
    )}`,
});

/** Commit an image; `content` is base64. 409 `already_exists` without `replace`. */
export const addUiReference = (
  project: string,
  fileName: string,
  content: string,
  replace: boolean,
) =>
  body(
    api.PUT("/api/projects/{name}/ui-references", {
      ...named(project, fileName),
      body: { content, replace },
    }),
  );

export const describeUiReference = (
  project: string,
  fileName: string,
  about: Schemas["ImageAbout"],
) =>
  body(
    api.POST("/api/projects/{name}/ui-references", {
      ...named(project, fileName),
      body: about,
    }),
  );

export const removeUiReference = (project: string, fileName: string) =>
  body(
    api.DELETE("/api/projects/{name}/ui-references", named(project, fileName)),
  );
