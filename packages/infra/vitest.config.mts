import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    globals: true,
    environment: "node",
    include: [
      "src/**/__tests__/**/*.{ts,tsx}",
      "test/**/*.{spec,test}.{ts,tsx}",
      "src/**/*.{spec,test}.{ts,tsx}",
    ],
    clearMocks: true,
    // CDK synthesis in these tests takes far longer than vitest's 5s default.
    testTimeout: 120000,
    hookTimeout: 120000,
  },
});