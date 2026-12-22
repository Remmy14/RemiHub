export type AgentAccessUser = { role: string; modules: readonly string[] } | null;

export function qaAgentReviewer(user: AgentAccessUser, mode: string): boolean {
  return (mode === "qa" || mode === "qa-emulator") &&
    (user?.role === "admin" || user?.modules.includes("agent_read") === true);
}

export function canOpenAgent(user: AgentAccessUser, mode: string): boolean {
  return user?.role === "admin" || qaAgentReviewer(user, mode);
}
