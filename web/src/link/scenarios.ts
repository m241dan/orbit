export const DRAFT_SCENARIO = "draft";
export const RETIRED_SCENARIO = "retired";

export function isWaitingForApproval(approval: string, status: string): boolean {
  return approval === DRAFT_SCENARIO && status !== RETIRED_SCENARIO;
}
