const API_BASE = "http://127.0.0.1:8000";

export async function ensureExtensionUserInDb(
  token: string,
  profile?: {
    email?: string | null;
    full_name?: string | null;
    avatar_url?: string | null;
  }
) {
  const res = await fetch(`${API_BASE}/auth/sync`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`,
      "X-Client-Source": "extension",
    },
    body: JSON.stringify({
      email: profile?.email ?? null,
      full_name: profile?.full_name ?? null,
      avatar_url: profile?.avatar_url ?? null,
      source: "extension",
    }),
  });

  if (!res.ok) {
    throw new Error(`Extension DB sync failed: ${res.status}`);
  }
  return res.json();
}