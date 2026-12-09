import { env } from "cloudflare:test";
import { expect, it } from "vitest";
import { VOCAB } from "../src/vocab.generated";

it("src/vocab.generated.ts matches data/taxonomy.json (run `npm run gen:vocab` if this fails)", () => {
  expect(JSON.parse(JSON.stringify(VOCAB))).toEqual(JSON.parse(env.EXPECTED_VOCAB));
});
