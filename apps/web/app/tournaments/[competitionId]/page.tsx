import type { ReactElement } from "react";

import { TournamentDetail } from "@/components/tournaments/TournamentDetail";

type TournamentPageProps = {
  params: Promise<{
    competitionId: string;
  }>;
};

export default async function TournamentPage({
  params
}: TournamentPageProps): Promise<ReactElement> {
  const { competitionId } = await params;
  return <TournamentDetail competitionId={competitionId} />;
}

