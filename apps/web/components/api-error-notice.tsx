"use client";

import type { ReactElement } from "react";

import { apiFailureDetails } from "@/lib/api";

export function ApiErrorNotice({
  title,
  error,
  fallbackEndpoint
}: {
  title: string;
  error: unknown;
  fallbackEndpoint: string;
}): ReactElement {
  const details = apiFailureDetails(error, fallbackEndpoint);

  return (
    <div className="state state-error api-error-notice">
      <strong>{title}</strong>
      <span>{details.message}</span>
      <div className="api-error-meta" aria-label="API failure details">
        <span>{details.statusLabel}</span>
        <code>{details.endpoint}</code>
      </div>
      <a className="primary-link" href={details.dataHealthHref}>
        Open Data Health
      </a>
    </div>
  );
}
