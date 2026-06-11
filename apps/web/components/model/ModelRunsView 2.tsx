"use client";

import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { fetchEndpointStatus, type EndpointStatus } from "@/lib/api";

export function ModelRunsView(): ReactElement {
  const [status, setStatus] = useState<EndpointStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setError(null);
    fetchEndpointStatus("/api/model/runs")
      .then((payload) => {
        if (alive) {
          setStatus(payload);
        }
      })
      .catch((apiError: Error) => {
        if (alive) {
          setError(apiError.message);
        }
      });
    return () => {
      alive = false;
    };
  }, []);

  if (error) {
    return (
      <main className="model-shell">
        <div className="state state-error">Could not load model runs: {error}</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Model</p>
          <h1>Model Runs</h1>
        </div>
      </header>

      <section className="tabs" aria-label="Model sections">
        <a href="/model">Matches</a>
        <a href="/model/performance">Performance</a>
        <a href="/model/calibration">Calibration</a>
        <span className="tab-active">Runs</span>
      </section>

      {!status ? <div className="state">Checking model run endpoint...</div> : null}
      {status ? (
        <section className="dashboard-panel endpoint-panel">
          <div>
            <span className={`status ${status.ok ? "status-healthy" : "status-warning"}`}>
              {status.label}
            </span>
            <strong>{status.path}</strong>
            <span>HTTP {status.status}</span>
          </div>
          <p>
            The frontend route is ready. The backend run-history endpoint still needs to
            be implemented before historical prediction runs can be listed here.
          </p>
        </section>
      ) : null}

      <section className="kpi-grid">
        <div>
          <span>Available model pages</span>
          <strong>3</strong>
        </div>
        <div>
          <span>Run history source</span>
          <strong>{status?.ok ? "API" : "Pending"}</strong>
        </div>
      </section>
    </main>
  );
}
