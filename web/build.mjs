import { mkdirSync, writeFileSync } from "node:fs";

mkdirSync("dist", { recursive: true });
writeFileSync(
  "dist/index.html",
  "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Constellation Scheduler</title></head><body><p>Constellation Scheduler</p></body></html>\n",
);
