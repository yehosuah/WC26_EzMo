"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { formatDateTime, formatInteger, runStatusClass } from "@/components/model/model-run-utils";
import {
  fetchJobs,
  rerunJobAction,
  type JobRerunAction,
  type JobRunRow,
  type JobsResponse
} from "@/lib/api";

function formatDuration(durationMs: number | null): string {
  if (durationMs === null) {
    return "n/a";
  }
  if (durationMs < 1000) {
    return `${durationMs} ms`;
  }
  const seconds = durationMs / 1000;
  if (seconds < 60) {
    return `${seconds.toFixed(1)} s`;
  }
  return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

function resultSummary(job: JobRunRow): string {
  if (job.error_message) {
    return job.error_message;
  }
  const matchesPredicted = numberValue(job.result.matches_predicted);
  if (matchesPredicted !== null) {
    return `${formatInteger(matchesPredicted)} predicted`;
  }
  const recordsUpdated = numberValue(job.result.records_updated);
  const recordsCreated = numberValue(job.result.records_created);
  const recordsSeen = numberValue(job.result.records_seen);
  const scoredPredictions = numberValue(job.result.scored_predictions);
  const sampleCount = numberValue(job.result.sample_count);
  if (recordsSeen !== null || recordsUpdated !== null || recordsCreated !== null) {
    return [
      recordsSeen !== null ? `${formatInteger(recordsSeen)} seen` : null,
      recordsUpdated !== null ? `${formatInteger(recordsUpdated)} updated` : null,
      recordsCreated !== null ? `${formatInteger(recordsCreated)} created` : null
    ]
      .filter(Boolean)
      .join(" · ");
  }
  if (scoredPredictions !== null) {
    return `${formatInteger(scoredPredictions)} scored`;
  }
  if (sampleCount !== null) {
    return `${formatInteger(sampleCount)} samples`;
  }
  return Object.keys(job.result).length > 0 ? "Result stored" : "No result payload";
}

function actionTitle(action: JobRerunAction): string {
  if (action.enabled) {
    return action.description;
  }
  return "Available from localhost when local Docker reruns are enabled.";
}

export function JobOperationsView(): ReactElement {
  const [data, setData] = useState<JobsResponse | null>(null);
  const [error, setError] = useState<unknown | null>(null);
  const [queuedMessage, setQueuedMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<unknown | null>(null);
  const [pendingAction, setPendingAction] = useState<string | null>(null);

  const loadJobs = useMemo(
    () => () =>
      fetchJobs()
        .then((payload) => {
          setData(payload);
          setError(null);
        })
        .catch((apiError: unknown) => {
          setError(apiError);
        }),
    []
  );

  useEffect(() => {
    let alive = true;
    fetchJobs()
      .then((payload) => {
        if (alive) {
          setData(payload);
        }
      })
      .catch((apiError: unknown) => {
        if (alive) {
          setError(apiError);
        }
      });
    return () => {
      alive = false;
    };
  }, []);

  async function queueAction(actionKey: string): Promise<void> {
    setPendingAction(actionKey);
    setActionError(null);
    setQueuedMessage(null);
    try {
      const result = await rerunJobAction(actionKey);
      setQueuedMessage(`Queued ${result.action_key} as ${result.task_id}`);
      await loadJobs();
    } catch (apiError) {
      setActionError(apiError);
    } finally {
      setPendingAction(null);
    }
  }

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice title="Could not load job operations" error={error} fallbackEndpoint="/api/jobs" />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading job operations...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell jobs-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Docker task queue</p>
          <h1>Job Operations</h1>
        </div>
        <div className="header-meta">
          <span>Generated {formatDateTime(data.generated_at)}</span>
        </div>
      </header>

      <section className="kpi-grid">
        <div>
          <span>Tracked jobs</span>
          <strong>{formatInteger(data.summary.total_tracked)}</strong>
          <small>Celery task lifecycle rows</small>
        </div>
        <div>
          <span>Running</span>
          <strong>{formatInteger(data.summary.running)}</strong>
          <small>Queued or started tasks</small>
        </div>
        <div>
          <span>Failed last 24h</span>
          <strong>{formatInteger(data.summary.failed_last_24h)}</strong>
          <small>Completed with errors</small>
        </div>
        <div>
          <span>Last success</span>
          <strong>{formatDateTime(data.summary.last_success_at)}</strong>
          <small>Most recent successful task</small>
        </div>
      </section>

      <section className="dashboard-panel jobs-actions-panel">
        <div className="panel-heading">
          <div>
            <span>Manual reruns</span>
            <h2>Local actions</h2>
          </div>
        </div>
        <div className="jobs-actions">
          {data.rerun_actions.map((action) => (
            <button
              aria-label={action.label}
              disabled={!action.enabled || pendingAction !== null}
              key={action.action_key}
              onClick={() => void queueAction(action.action_key)}
              title={actionTitle(action)}
              type="button"
            >
              <strong>{action.label}</strong>
              <span>{action.task_name}</span>
            </button>
          ))}
        </div>
        {queuedMessage ? <div className="ops-note jobs-queued-note">{queuedMessage}</div> : null}
        {actionError ? (
          <ApiErrorNotice title="Could not queue job" error={actionError} fallbackEndpoint="/api/jobs" />
        ) : null}
      </section>

      <section className="dashboard-panel">
        <div className="panel-heading">
          <div>
            <span>Recent task results</span>
            <h2>Job history</h2>
          </div>
        </div>
        <div className="table-wrap dashboard-table jobs-table">
          <table>
            <thead>
              <tr>
                <th>Task</th>
                <th>Status</th>
                <th>Queued</th>
                <th>Started</th>
                <th>Completed</th>
                <th>Duration</th>
                <th>Trigger</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {data.recent_jobs.length === 0 ? (
                <tr>
                  <td colSpan={8}>No Celery jobs have been tracked yet.</td>
                </tr>
              ) : null}
              {data.recent_jobs.map((job) => (
                <tr key={job.task_id}>
                  <td>
                    <strong>{job.label}</strong>
                    <span>{job.task_id}</span>
                  </td>
                  <td>
                    <span className={runStatusClass(job.status)}>{job.status}</span>
                  </td>
                  <td>{formatDateTime(job.enqueued_at)}</td>
                  <td>{formatDateTime(job.started_at)}</td>
                  <td>{formatDateTime(job.completed_at)}</td>
                  <td>{formatDuration(job.duration_ms)}</td>
                  <td>{job.triggered_by}</td>
                  <td>{resultSummary(job)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
