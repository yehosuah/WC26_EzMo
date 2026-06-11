import { Suspense } from "react";
import type { ReactElement } from "react";

import { DataHealthView } from "@/components/data-health-view";

export default function DataHealthPage(): ReactElement {
  return (
    <Suspense
      fallback={
        <main className="model-shell">
          <div className="state">Loading data health...</div>
        </main>
      }
    >
      <DataHealthView />
    </Suspense>
  );
}
