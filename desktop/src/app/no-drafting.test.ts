/** Drafting a single ticket left the app (T143): nothing names it or asks its routes. The
 * daemon keeps them until T168, so the generated schema still has them. */
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

import { expect, it } from "vitest";

const SRC = resolve(__dirname, "..");

it("has no text and no request for drafting a ticket", () => {
  const left = readdirSync(SRC, { recursive: true, encoding: "utf-8" })
    .filter((file) => /\.tsx?$/.test(file) && !/\.(test|gen)\./.test(file))
    .filter((file) =>
      // "Describe it from the code" is the offer for CONTEXT.md.
      /Describe it(?! from the code)|\/tickets\/draft/.test(
        readFileSync(resolve(SRC, file), "utf-8"),
      ),
    );
  expect(left).toEqual([]);
});
