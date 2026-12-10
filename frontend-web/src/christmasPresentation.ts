import type { Gift, GiftStatus, Summary } from "./api/christmasApi";

const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export function money(value: string | number | null | undefined): string {
  if (value == null || value === "") return "Price missing";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? currency.format(parsed) : "Price missing";
}
export function budgetPercent(summary: Summary): number {
  const budget = Number(summary.budget);
  if (!Number.isFinite(budget) || budget <= 0) return Number(summary.projected_spending) === 0 ? 0 : 100;
  return Math.min(100, Math.max(0, Number(summary.projected_spending) / budget * 100));
}
export const shoppingLabels: Record<GiftStatus, string> = {
  Idea: "To purchase", Purchased: "Awaiting delivery", Delivered: "Awaiting wrapping", Wrapped: "Wrapped",
};
export function safeProductLink(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch { return null; }
}
export function filterGifts(gifts: Gift[], search: string, recipientId: string, giver: string, status: string): Gift[] {
  const term = search.trim().toLocaleLowerCase();
  return gifts.filter((gift) =>
    (!recipientId || gift.recipient_id === recipientId) &&
    (!giver || gift.giver_name === giver) &&
    (!status || gift.status === status) &&
    (!term || [gift.name, gift.recipient_name, gift.giver_name, gift.retailer]
      .some((value) => (value || "").toLocaleLowerCase().includes(term)))
  );
}
