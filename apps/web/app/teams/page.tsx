import { Suspense, type ReactElement } from "react";

import { TeamsView } from "@/components/teams-view";

export default function TeamsPage(): ReactElement {
  return (
    <Suspense
      fallback={
        <main className="model-shell">
          <div className="state">Loading teams...</div>
        </main>
      }
    >
      <TeamsView />
    </Suspense>
  );
}
