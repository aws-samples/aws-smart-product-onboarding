import { defineConfig, globalIgnores } from "eslint/config";
import tseslint from "typescript-eslint";
import importPlugin from "eslint-plugin-import";
import prettierRecommended from "eslint-plugin-prettier/recommended";
import globals from "globals";

export default defineConfig([
  globalIgnores([
    "**/*.js",
    "**/*.d.ts",
    "**/node_modules/**",
    "**/*.generated.ts",
    "**/coverage/**",
    "**/src/api/schema.d.ts",
  ]),
  importPlugin.flatConfigs.typescript,
  prettierRecommended,
  {
    files: ["**/*.ts", "**/*.tsx"],
    plugins: { "@typescript-eslint": tseslint.plugin },
    languageOptions: {
      parser: tseslint.parser,
      ecmaVersion: 2022,
      sourceType: "module",
      parserOptions: {
        project: "./tsconfig.dev.json",
        tsconfigRootDir: import.meta.dirname,
      },
      globals: { ...globals.node, ...globals.jest },
    },
    settings: {
      "import/parsers": { "@typescript-eslint/parser": [".ts", ".tsx"] },
      "import/resolver": {
        node: {},
        typescript: { project: "./tsconfig.dev.json", alwaysTryTypes: true },
      },
    },
    rules: {
      "@typescript-eslint/no-require-imports": ["error"],
      "import/no-extraneous-dependencies": [
        "error",
        {
          devDependencies: [
            "**/src/**/*.test.ts",
            "**/src/**/*.test.tsx",
            "**/src/setupTests.ts",
            "vite.config.mjs",
          ],
          optionalDependencies: false,
          peerDependencies: true,
        },
      ],
      "import/no-unresolved": ["error"],
      "import/order": [
        "warn",
        {
          groups: ["builtin", "external"],
          alphabetize: { order: "asc", caseInsensitive: true },
        },
      ],
      "import/no-duplicates": ["error"],
      "no-shadow": ["off"],
      "@typescript-eslint/no-shadow": ["error"],
      "key-spacing": ["error"],
      "no-multiple-empty-lines": ["error"],
      "@typescript-eslint/no-floating-promises": ["error"],
      "no-return-await": ["off"],
      "@typescript-eslint/return-await": ["error"],
      "no-trailing-spaces": ["error"],
      "dot-notation": ["error"],
      "no-bitwise": ["error"],
      "@typescript-eslint/member-ordering": [
        "error",
        {
          default: [
            "public-static-field",
            "public-static-method",
            "protected-static-field",
            "protected-static-method",
            "private-static-field",
            "private-static-method",
            "field",
            "constructor",
            "method",
          ],
        },
      ],
    },
  },
]);
