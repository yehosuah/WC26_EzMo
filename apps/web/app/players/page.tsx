import { Suspense, type ReactElement } from "react";

import { PlayersView } from "@/components/players-view";

export default function PlayersPage(): ReactElement {
  return (
    <Suspense
      fallback={
        <main className="model-shell">
          <div className="state">Loading players...</div>
        </main>
      }
    >
      <PlayersView />
    </Suspense>
  );
}
