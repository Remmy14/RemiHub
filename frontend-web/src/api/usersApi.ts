import { apiRequest } from "./authenticatedApi";

export type EnrolledUser = {
  id: string;
  firebase_uid: string;
  email: string;
  display_name: string | null;
  role: "admin" | "member";
  is_active: boolean;
  modules: string[];
  last_login_at: string | null;
};

type UsersResponse<T> = { success: true; data: T };

export async function listEnrolledUsers(): Promise<EnrolledUser[]> {
  return (await apiRequest<UsersResponse<EnrolledUser[]>>("/auth/users")).data;
}

export async function enrollMember(firebaseUid: string, email: string): Promise<EnrolledUser> {
  const response = await apiRequest<UsersResponse<EnrolledUser>>("/auth/users", {
    method: "POST",
    body: JSON.stringify({ firebase_uid: firebaseUid, email }),
  });
  return response.data;
}

export async function updateMemberAccess(
  userId: string,
  isActive: boolean,
  modules: string[],
): Promise<EnrolledUser> {
  const response = await apiRequest<UsersResponse<EnrolledUser>>(
    `/auth/users/${encodeURIComponent(userId)}`,
    { method: "PATCH", body: JSON.stringify({ is_active: isActive, modules }) },
  );
  return response.data;
}
