"use client";

import { useEffect, useState } from "react";
import { useAuth, useUser } from "@clerk/nextjs";
import { syncUserWithBackend } from "../lib/sync-user";

export function AuthSyncGate() {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const { user } = useUser();
  const [status, setStatus] = useState<"idle" | "syncing" | "synced" | "error">("idle");

  useEffect(() => {
    if (!isLoaded || !isSignedIn) return;

    let active = true;
    setStatus("syncing");

    syncUserWithBackend(
      getToken,
      {
        email: user?.primaryEmailAddress?.emailAddress ?? null,
        full_name: user?.fullName ?? null,
        avatar_url: user?.imageUrl ?? null,
      },
      "web"
    )
      .then(() => {
        if (active) setStatus("synced");
      })
      .catch(() => {
        if (active) setStatus("error");
      });

    return () => {
      active = false;
    };
  }, [isLoaded, isSignedIn, getToken, user]);

  if (!isSignedIn || status === "idle") return null;

  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-stone-800 bg-[#141210] px-3 py-1 text-xs text-stone-200">
      <span
        className={`h-2 w-2 rounded-full ${
          status === "synced"
            ? "bg-amber-400"
            : status === "error"
              ? "bg-rose-400"
              : "bg-amber-300 animate-pulse"
        }`}
      />
      {status === "syncing" && "Syncing DB..."}
      {status === "synced" && "DB Ready"}
      {status === "error" && "Sync Retry Needed"}
    </span>
  );
}