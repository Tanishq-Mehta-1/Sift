import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  functions: {
    siftapi: {
      name: "Sift API",
      source: "api/index.js",
      env: {
        SIFT_ACCESS_TOKEN: { value: process.env.SIFT_ACCESS_TOKEN, required: true },
        SIFT_ORIGIN: { value: process.env.SIFT_ORIGIN, required: true },
      },
    },
  },
});
