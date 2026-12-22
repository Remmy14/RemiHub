export function agentStatusName(phase: string | null | undefined, status: string): string {
  const label = (value: string | null | undefined) => value?.trim()
    ? value.trim().split(/[_\s-]+/).filter(Boolean)
        .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase()).join(" ")
    : "Unknown";
  return `Stage: ${label(phase)}; State: ${label(status)}`;
}
