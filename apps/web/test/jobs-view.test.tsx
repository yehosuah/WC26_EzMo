import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { JobOperationsView } from "@/components/jobs-view";

const jobsPayload = {
  generated_at: "2026-06-10T12:05:00Z",
  summary: {
    total_tracked: 2,
    running: 1,
    failed_last_24h: 1,
    last_success_at: "2026-06-10T12:03:04Z"
  },
  rerun_actions: [
    {
      action_key: "sync-results",
      label: "Sync results",
      task_name: "wc26.sync_results",
      description: "Refresh completed match results from configured sources.",
      enabled: true,
      local_only: true
    },
    {
      action_key: "run-predictions",
      label: "Run predictions",
      task_name: "wc26.run_predictions",
      description: "Rebuild prediction snapshots for the current slate.",
      enabled: true,
      local_only: true
    },
    {
      action_key: "recalibrate",
      label: "Recalibrate",
      task_name: "wc26.recalibrate",
      description: "Fit the latest rolling calibrator from scored predictions.",
      enabled: true,
      local_only: true
    }
  ],
  recent_jobs: [
    {
      task_id: "task_predict_success",
      task_name: "wc26.run_predictions",
      action_key: "run-predictions",
      label: "Run predictions",
      status: "success",
      enqueued_at: "2026-06-10T12:03:00Z",
      started_at: "2026-06-10T12:03:01Z",
      completed_at: "2026-06-10T12:03:04Z",
      duration_ms: 3000,
      args: [],
      kwargs: {},
      result: { matches_predicted: 104 },
      error_message: null,
      triggered_by: "local_api"
    },
    {
      task_id: "task_sync_failed",
      task_name: "wc26.sync_results",
      action_key: "sync-results",
      label: "Sync results",
      status: "failed",
      enqueued_at: "2026-06-10T11:58:00Z",
      started_at: "2026-06-10T11:59:00Z",
      completed_at: "2026-06-10T12:00:00Z",
      duration_ms: 60000,
      args: [],
      kwargs: {},
      result: {},
      error_message: "source timeout",
      triggered_by: "celery-beat"
    }
  ]
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("JobOperationsView", () => {
  it("shows recent task results and dispatches a local rerun action", async () => {
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/jobs/actions/run-predictions/run")) {
        return Promise.resolve({
          ok: true,
          status: 202,
          json: async () => ({
            action_key: "run-predictions",
            task_name: "wc26.run_predictions",
            task_id: "celery_task_123",
            status: "queued",
            enqueued_at: "2026-06-10T12:06:00Z"
          })
        } as Response);
      }
      if (url.includes("/api/jobs")) {
        expect(init?.cache).toBe("no-store");
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => jobsPayload
        } as Response);
      }
      throw new Error(`Unexpected request ${url}`);
    });

    render(<JobOperationsView />);

    expect(await screen.findByRole("heading", { name: "Job Operations" })).toBeInTheDocument();
    expect(screen.getByText("task_predict_success")).toBeInTheDocument();
    expect(screen.getByText("104 predicted")).toBeInTheDocument();
    expect(screen.getByText("source timeout")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Run predictions" }));

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/jobs/actions/run-predictions/run"),
        expect.objectContaining({ method: "POST" })
      );
    });
    expect(await screen.findByText("Queued run-predictions as celery_task_123")).toBeInTheDocument();
  });
});
