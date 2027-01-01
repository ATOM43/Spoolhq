import { IMAGE_VIEWS, MAX_IMAGE_BYTES } from "@/entities/plan";

/** A screenshot that is chosen, not sent yet. */
export interface Shot {
  id: number;
  file: File;
  /** The name it gets in the repository, after the feature's id. */
  name: string;
  view: keyof typeof IMAGE_VIEWS;
}

/** What the daemon takes in a name; with the id and a number it stays below its 100. */
const STEM_MAX = 80;

/** The real type by the first bytes: a browser goes by the name alone. */
async function extension(file: File): Promise<"png" | "jpg" | null> {
  const start = new Uint8Array(await file.slice(0, 4).arrayBuffer());
  const is = (...bytes: number[]) => bytes.every((b, i) => start[i] === b);
  return is(0x89, 0x50, 0x4e, 0x47)
    ? "png"
    : is(0xff, 0xd8, 0xff)
      ? "jpg"
      : null;
}

/** `name`, or `name-2` and so on when it is taken, whatever its case. */
export function freeName(name: string, taken: readonly string[]): string {
  const used = new Set(taken.map((other) => other.toLowerCase()));
  const dot = name.lastIndexOf(".");
  let free = name;
  for (let n = 2; used.has(free.toLowerCase()); n += 1) {
    free = `${name.slice(0, dot)}-${String(n)}${name.slice(dot)}`;
  }
  return free;
}

function repositoryName(file: File, ext: string): string {
  const stem = file.name
    .replace(/\.[^.]*$/, "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^A-Za-z0-9 ._-]+/g, "-")
    .slice(0, STEM_MAX)
    .replace(/^[ .-]+|[ .-]+$/g, "");
  return `${stem || "screenshot"}.${ext}`;
}

let lastId = 0;

/** The files that can be sent, each under a name of its own, and why the others can't. */
export async function readShots(
  files: readonly File[],
  present: readonly Shot[],
): Promise<{ shots: Shot[]; refused: string[] }> {
  const shots: Shot[] = [];
  const refused: string[] = [];
  for (const file of files) {
    const ext = await extension(file).catch(() => null);
    if (file.size > MAX_IMAGE_BYTES) {
      refused.push(`${file.name} is over 5 MB`);
    } else if (ext === null) {
      refused.push(`${file.name} isn't a PNG or JPEG image`);
    } else {
      const taken = [...present, ...shots].map((shot) => shot.name);
      lastId += 1;
      shots.push({
        id: lastId,
        file,
        name: freeName(repositoryName(file, ext), taken),
        view: "current",
      });
    }
  }
  return { shots, refused };
}
