import { defineConfig, globalIgnores } from "eslint/config";
import importPlugin from "eslint-plugin-import";
import prettierRecommended from "eslint-plugin-prettier/recommended";
import globals from "globals";
import tseslint from "typescript-eslint";

const typedRules = {
  "@typescript-eslint/no-require-imports": ["error"],
  "import/no-extraneous-dependencies": [
    "error",
    {
      devDependencies: ["**/test/**", "**/build-tools/**"],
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
};

export default defineConfig([
  globalIgnores([
    "packages/**",
    "dist/**",
    "**/dist/**",
    "**/coverage/**",
    "**/.venv/**",
  ]),
  importPlugin.flatConfigs.typescript,
  prettierRecommended,
  {
    files: ["**/*.ts", "**/*.tsx"],
    plugins: { "@typescript-eslint": tseslint.plugin },
    languageOptions: {
      parser: tseslint.parser,
      ecmaVersion: 2018,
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
    rules: typedRules,
  },
  {
    files: ["**/*.{js,mjs,cjs}"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: { ...globals.node },
    },
    settings: {
      "import/resolver": {
        node: {},
        typescript: { project: "./tsconfig.dev.json", alwaysTryTypes: true },
      },
    },
    rules: {
      "import/no-extraneous-dependencies": [
        "error",
        {
          devDependencies: [
            "**/test/**",
            "**/build-tools/**",
            "eslint.config.mjs",
          ],
          optionalDependencies: false,
          peerDependencies: true,
        },
      ],
      "import/no-unresolved": ["error"],
      "import/order": typedRules["import/order"],
      "import/no-duplicates": ["error"],
      "key-spacing": ["error"],
      "no-multiple-empty-lines": ["error"],
      "no-trailing-spaces": ["error"],
      "dot-notation": ["error"],
      "no-bitwise": ["error"],
    },
  },
]);
