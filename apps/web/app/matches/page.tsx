import { MatchesView } from "@/components/matches-view";
import { Suspense, type ReactElement } from "react";

export default function MatchesPage(): ReactElement {
  return (
    <Suspense
      fallback={
        <main className="model-shell">
          <div className="state">Loading matches...</div>
        </main>
      }
    >
      <MatchesView />
    </Suspense>
  );
}
