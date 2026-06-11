import type { ModelRunRow } from "@/lib/api";

export function isTrainedCalibrationRun(run: ModelRunRow): boolean {
  const calibration = run.metadata.calibration;
  if (
    calibration &&
    typeof calibration === "object" &&
    "is_trained" in calibration &&
    (calibration as { is_trained?: unknown }).is_trained === true
  ) {
    return true;
  }
  return run.calibration_version !== "uncalibrated_v0";
}

export function latestTrainedCalibrationRun(runs: ModelRunRow[]): ModelRunRow | null {
  return runs.find(isTrainedCalibrationRun) ?? null;
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "n/a";
  }
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(new Date(value));
}

export function formatInteger(value: number): string {
  return new Intl.NumberFormat("en").format(value);
}

export function formatMetric(value: number | null | undefined): string {
  return value === null || value === undefined ? "n/a" : value.toFixed(3);
}

export function runStatusClass(status: string): string {
  return `status status-${status}`;
}
