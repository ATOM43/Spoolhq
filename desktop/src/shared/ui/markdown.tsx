import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";

// Module-level, so each render passes the same array (react-markdown reprocesses on change).
const PLUGINS = [remarkGfm];

/**
 * Untrusted markdown (specs, tickets, agent text) as React elements. Raw HTML is
 * dropped (`skipHtml`), never parsed; link and image URLs go through react-markdown's
 * transform, which empties anything but http(s), mailto, tel and relative URLs, so
 * `javascript:` can't run. No `dangerouslySetInnerHTML` anywhere. GitHub-style markdown
 * (`remark-gfm`) adds tables and task lists, whose checkboxes are always disabled.
 * `htmlAsText` shows raw HTML as the text it is instead of dropping it, where a reader
 * must see all of it; without `rehype-raw` it is never parsed either way.
 */
export function Markdown({
  source,
  htmlAsText = false,
}: {
  source: string;
  htmlAsText?: boolean;
}) {
  return (
    <div className="markdown text-sm">
      <ReactMarkdown
        skipHtml={!htmlAsText}
        remarkPlugins={PLUGINS}
        urlTransform={defaultUrlTransform}
        components={{
          // The app has no opener: a click would navigate the webview away.
          a: ({ href, children }) => (
            <a
              href={href}
              title={href}
              onClick={(event) => {
                event.preventDefault();
              }}
            >
              {children}
            </a>
          ),
        }}
      >
        {source}
      </ReactMarkdown>
    </div>
  );
}
