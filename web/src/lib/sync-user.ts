const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export type UserProfilePayload = {
  email?: string | null;
  full_name?: string | null;
  avatar_url?: string | null;
};

export async function syncUserWithBackend(
  getToken: () => Promise<string | null>,
  profile?: UserProfilePayload,
  source: "web" | "extension" = "web",
  force = false
) {
  const token = await getToken();
  if (!token) return null;

  const cacheKey = `se_synced_${token.slice(-16)}`;
  if (!force && typeof window !== "undefined" && sessionStorage.getItem(cacheKey)) {
    return true;
  }

  const res = await fetch(`${API_BASE}/auth/sync`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      "X-Client-Source": source,
    },
    body: JSON.stringify({
      email: profile?.email ?? null,
      full_name: profile?.full_name ?? null,
      avatar_url: profile?.avatar_url ?? null,
      source,
    }),
    cache: "no-store",
  });

  if (!res.ok) {
    throw new Error(`Auth sync failed (${res.status})`);
  }

  if (typeof window !== "undefined") {
    sessionStorage.setItem(cacheKey, "1");
  }
  return res.json();
}