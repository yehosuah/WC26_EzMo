import type { ReactElement } from "react";

import { TeamDetailView } from "@/components/team-detail-view";

export default async function TeamDetailPage({
  params
}: {
  params: Promise<{ teamId: string }>;
}): Promise<ReactElement> {
  const { teamId } = await params;
  return <TeamDetailView teamId={teamId} />;
}
