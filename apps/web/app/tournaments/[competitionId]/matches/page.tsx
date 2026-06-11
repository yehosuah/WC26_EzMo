import type { ReactElement } from "react";

import { TournamentDetail } from "@/components/tournaments/TournamentDetail";

type TournamentMatchesPageProps = {
  params: Promise<{
    competitionId: string;
  }>;
};

export default async function TournamentMatchesPage({
  params
}: TournamentMatchesPageProps): Promise<ReactElement> {
  const { competitionId } = await params;
  return <TournamentDetail competitionId={competitionId} initialTab="Matches" />;
}
