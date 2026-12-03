import { describe, expect, it } from "vitest";

import type { JobStage, Upload } from "@/lib/types";
import { isActive } from "@/lib/upload-status";

function upload(stage: JobStage | null): Upload {
  return {
    id: "u1",
    original_filename: "a.csv",
    kind: "csv",
    size_bytes: 1,
    status: "processing",
    created_at: "2026-12-03T00:00:00Z",
    job: stage
      ? ({ id: "j1", upload_id: "u1", stage } as unknown as Upload["job"])
      : null,
  };
}

describe("isActive", () => {
  it.each([
    "queued",
    "extracting",
    "normalizing",
    "categorizing",
    "analyzing",
  ] as JobStage[])("keeps polling while %s", (stage) => {
    expect(isActive(upload(stage))).toBe(true);
  });

  it.each(["complete", "failed"] as JobStage[])("stops once %s", (stage) => {
    expect(isActive(upload(stage))).toBe(false);
  });

  it("does not poll an upload with no job", () => {
    expect(isActive(upload(null))).toBe(false);
  });
});
