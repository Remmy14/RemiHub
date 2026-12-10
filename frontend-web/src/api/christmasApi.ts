import { apiRequest } from "./authenticatedApi";

export type GiftStatus = "Idea" | "Purchased" | "Delivered" | "Wrapped";
export const giftStatuses: GiftStatus[] = ["Idea", "Purchased", "Delivered", "Wrapped"];
export type Summary = {
  budget: string;
  actual_spending: string;
  projected_spending: string;
  remaining_actual: string;
  remaining_projected: string;
  over_budget_actual: boolean;
  over_budget_projected: boolean;
  gift_count: number;
  unpriced_gift_count: number;
  missing_actual_count: number;
  status_counts: Record<GiftStatus, number>;
};
export type ChristmasYear = { year: number; created_at: string };
export type Recipient = {
  id: string; year: number; name: string; is_child: boolean; is_complete: boolean;
  sort_order: number; summary: Summary; sections: GiverSection[];
};
export type GiverSection = {
  id: string; year: number; recipient_id: string; name: string; budget: string;
  sort_order: number; summary: Summary;
};
export type Gift = {
  id: string; year: number; recipient_id: string; section_id: string;
  name: string; status: GiftStatus; estimated_cost: string | null;
  actual_cost: string | null; product_link: string | null; retailer: string | null;
  notes: string | null; hiding_location: string | null;
  purchased_by_user_id: string | null; recipient_name?: string; giver_name?: string;
};
export type Dashboard = { year: number; summary: Summary; recipients: Recipient[]; giver_totals: { name: string; summary: Summary }[] };
export type ChildrenComparison = { year: number; children: Recipient[]; giver_totals: { name: string; summary: Summary }[] };
export type RecipientCreate = Pick<Recipient, "name" | "is_child" | "sort_order">;
export type RecipientPatch = Partial<Pick<Recipient, "name" | "is_child" | "is_complete" | "sort_order">>;
export type SectionCreate = Pick<GiverSection, "name" | "budget" | "sort_order">;
export type SectionPatch = Partial<SectionCreate>;
export type GiftCreate = Pick<Gift, "section_id" | "name" | "status" | "estimated_cost" | "actual_cost" | "product_link" | "retailer" | "notes" | "hiding_location" | "purchased_by_user_id">;
export type GiftPatch = Partial<GiftCreate & Pick<Gift, "recipient_id">>;

type Envelope<T> = { success: boolean; data: T };
const base = "/christmas";
const yearPath = (year: number) => `${base}/years/${year}`;
const recipientPath = (year: number, id: string) => `${yearPath(year)}/recipients/${encodeURIComponent(id)}`;
const sectionPath = (year: number, recipientId: string, sectionId: string) =>
  `${recipientPath(year, recipientId)}/sections/${encodeURIComponent(sectionId)}`;
const giftPath = (year: number, id: string) => `${yearPath(year)}/gifts/${encodeURIComponent(id)}`;

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const result = await apiRequest<Envelope<T>>(path, { cache: "no-store", ...options });
  if (!result.success) throw new Error("Christmas request failed.");
  return result.data;
}
function write<T>(path: string, method: string, data: unknown) {
  return request<T>(path, { method, body: JSON.stringify(data) });
}
async function remove(path: string): Promise<void> {
  await apiRequest(path, { method: "DELETE" });
}

export const christmasApi = {
  years: () => request<ChristmasYear[]>(`${base}/years`),
  createYear: (year: number, copyFromYear: number | null) =>
    write<ChristmasYear>(`${base}/years`, "POST", { year, copy_from_year: copyFromYear }),
  dashboard: (year: number) => request<Dashboard>(`${yearPath(year)}/dashboard`),
  childrenComparison: (year: number) => request<ChildrenComparison>(`${yearPath(year)}/children-comparison`),
  recipients: (year: number) => request<Recipient[]>(`${yearPath(year)}/recipients`),
  recipient: (year: number, id: string) => request<Recipient>(recipientPath(year, id)),
  createRecipient: (year: number, values: RecipientCreate) =>
    write<Recipient>(`${yearPath(year)}/recipients`, "POST", values),
  updateRecipient: (year: number, id: string, values: RecipientPatch) =>
    write<Recipient>(recipientPath(year, id), "PATCH", values),
  deleteRecipient: (year: number, id: string) => remove(recipientPath(year, id)),
  sections: (year: number, recipientId: string) =>
    request<GiverSection[]>(`${recipientPath(year, recipientId)}/sections`),
  createSection: (year: number, recipientId: string, values: SectionCreate) =>
    write<GiverSection>(`${recipientPath(year, recipientId)}/sections`, "POST", values),
  updateSection: (year: number, recipientId: string, id: string, values: SectionPatch) =>
    write<GiverSection>(sectionPath(year, recipientId, id), "PATCH", values),
  deleteSection: (year: number, recipientId: string, id: string) =>
    remove(sectionPath(year, recipientId, id)),
  gifts: (year: number, filters: { recipient_id?: string; section_id?: string; status?: GiftStatus } = {}) =>
    request<Gift[]>(`${yearPath(year)}/gifts${query(filters)}`),
  gift: (year: number, id: string) => request<Gift>(giftPath(year, id)),
  createGift: (year: number, recipientId: string, values: GiftCreate) =>
    write<Gift>(`${recipientPath(year, recipientId)}/gifts`, "POST", values),
  updateGift: (year: number, id: string, values: GiftPatch) =>
    write<Gift>(giftPath(year, id), "PATCH", values),
  deleteGift: (year: number, id: string) => remove(giftPath(year, id)),
  shoppingList: (year: number, filters: { status?: GiftStatus; retailer?: string; recipient_id?: string } = {}) =>
    request<Gift[]>(`${yearPath(year)}/shopping-list${query(filters)}`),
};

function query(filters: Record<string, string | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  const value = params.toString();
  return value ? `?${value}` : "";
}
