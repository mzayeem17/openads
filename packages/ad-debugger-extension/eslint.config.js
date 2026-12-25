import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist/**", "coverage/**", "node_modules/**"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["scripts/**/*.mjs"],
    languageOptions: {
      // chrome, navigator, window and document appear in functions that Playwright runs inside the browser.
      globals: {
        console: "readonly",
        process: "readonly",
        setTimeout: "readonly",
        URL: "readonly",
        chrome: "readonly",
        navigator: "readonly",
        window: "readonly",
        document: "readonly",
        fetch: "readonly",
        Buffer: "readonly",
      },
    },
  },
);
