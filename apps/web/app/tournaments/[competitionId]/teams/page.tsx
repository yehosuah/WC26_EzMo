import type { ReactElement } from "react";

import { TournamentDetail } from "@/components/tournaments/TournamentDetail";

type TournamentTeamsPageProps = {
  params: Promise<{
    competitionId: string;
  }>;
};

export default async function TournamentTeamsPage({
  params
}: TournamentTeamsPageProps): Promise<ReactElement> {
  const { competitionId } = await params;
  return <TournamentDetail competitionId={competitionId} initialTab="Teams" />;
}
