/** The daemon's limit; a larger file isn't even read. */
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;

/** What an image shows, by the daemon's name for it. */
export const IMAGE_VIEWS = {
  current: "How it looks now",
  target: "How it should look",
} as const;

/** The file's bytes in base64, read in the webview. */
export function base64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const url = typeof reader.result === "string" ? reader.result : "";
      resolve(url.slice(url.indexOf(",") + 1));
    };
    reader.onerror = () => {
      reject(new Error("the file can't be read"));
    };
    reader.readAsDataURL(file);
  });
}
