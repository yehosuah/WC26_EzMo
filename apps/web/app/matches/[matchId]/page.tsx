import { MatchDetailView } from "@/components/match-detail-view";
import type { ReactElement } from "react";

type MatchPageProps = {
  params: Promise<{ matchId: string }>;
};

export default async function MatchPage({ params }: MatchPageProps): Promise<ReactElement> {
  const { matchId } = await params;
  return <MatchDetailView matchId={matchId} />;
}
