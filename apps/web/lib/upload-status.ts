import type { Upload } from "@/lib/types";

/**
 * Poll until a job reaches an end state. Listing the in-flight stages instead
 * left out "analyzing", so a page that looked during that stage stopped
 * polling and sat at 85% until it was refreshed.
 */
const FINISHED_STAGES = new Set(["complete", "failed"]);

export function isActive(upload: Upload): boolean {
  return upload.job ? !FINISHED_STAGES.has(upload.job.stage) : false;
}
