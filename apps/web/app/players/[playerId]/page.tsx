import type { ReactElement } from "react";

import { PlayerDetailView } from "@/components/player-detail-view";

type PlayerPageProps = {
  params: Promise<{
    playerId: string;
  }>;
};

export default async function PlayerPage({ params }: PlayerPageProps): Promise<ReactElement> {
  const { playerId } = await params;
  return <PlayerDetailView playerId={playerId} />;
}
