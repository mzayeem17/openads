import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "happy-dom",
    include: ["tests/**/*.test.ts"],
    coverage: {
      provider: "v8",
      include: [
        "src/core/**",
        "src/collector/collect.ts",
        "src/extension/view.ts",
        "src/cli.ts",
        "demo/fake-stack.ts",
      ],
      thresholds: { lines: 80, statements: 80, functions: 80, branches: 70 },
      reporter: ["text-summary", "text"],
    },
  },
});
