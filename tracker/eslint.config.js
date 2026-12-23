import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: [".wrangler/"] },
  js.configs.recommended,
  {
    languageOptions: {
      sourceType: "module",
      globals: { ...globals.serviceworker },
    },
  },
  {
    files: ["*.config.js"],
    languageOptions: { globals: { ...globals.node } },
  },
];
