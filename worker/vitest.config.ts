import path from "node:path";
import { cloudflareTest, readD1Migrations } from "@cloudflare/vitest-plugin";
import { readFileSync } from "node:fs";
import { defineConfig } from "vitest/config";
// @ts-expect-error plain JS helper
import { buildVocab } from "./scripts/gen-vocab.mjs";

// Vocab computed from the live taxonomy.json, so a test can catch drift in
// src/vocab.generated.ts (fix with `npm run gen:vocab`).
const taxonomy = JSON.parse(readFileSync(path.join(import.meta.dirname, "../data/taxonomy.json"), "utf8"));

export default defineConfig({
  plugins: [
    cloudflareTest(async () => ({
      wrangler: { configPath: "./wrangler.toml" },
      miniflare: {
        // Test-only values; real secrets are set with `wrangler secret put`.
        bindings: {
          TEST_MIGRATIONS: await readD1Migrations(path.join(import.meta.dirname, "migrations")),
          EXPECTED_VOCAB: JSON.stringify(buildVocab(taxonomy)),
          HASH_SALT: "test-salt-not-secret-0123456789",
          EXPORT_TOKEN: "test-export-token-0123456789abcdef0123456789",
        },
      },
    })),
  ],
  test: {
    setupFiles: ["./test/apply-migrations.ts"],
  },
});
