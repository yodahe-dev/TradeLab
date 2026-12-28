"use client";

import { useEffect, useRef } from "react";
import { useAuth, useUser } from "@clerk/nextjs";

const EXTENSION_ID = process.env.NEXT_PUBLIC_EXTENSION_ID || "";

export function ExtensionTokenBridge() {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const { user } = useUser();
  const lastTokenRef = useRef<string | null>(null);

  useEffect(() => {
    if (!isLoaded) return;
    let cancelled = false;

    const sendToExtension = async (force = false) => {
      if (!isSignedIn) {
        lastTokenRef.current = null;
        window.postMessage(
          { source: "SHADOW_EDGE_WEB", type: "CLERK_SIGNED_OUT" },
          window.location.origin
        );
        return;
      }

      try {
        const token = await getToken();
        if (!token || cancelled) return;
        if (!force && token === lastTokenRef.current) return;
        lastTokenRef.current = token;

        const profile = {
          email: user?.primaryEmailAddress?.emailAddress ?? null,
          full_name: user?.fullName ?? null,
          avatar_url: user?.imageUrl ?? null,
        };

        const message = {
          source: "SHADOW_EDGE_WEB",
          type: "CLERK_TOKEN",
          token,
          force,
          profile,
        };

        window.postMessage(message, window.location.origin);
        window.dispatchEvent(new CustomEvent("se:clerk-token", { detail: message }));

        const extApi = (window as unknown as {
          chrome?: {
            runtime?: {
              sendMessage?: (
                extensionId: string,
                message: { type: string; token: string; profile: typeof profile },
                callback: (response: unknown) => void
              ) => void;
              lastError?: { message?: string };
            };
          };
        }).chrome?.runtime;
        if (EXTENSION_ID && extApi?.sendMessage) {
          extApi.sendMessage(
            EXTENSION_ID,
            { type: "SE_SET_TOKEN", token, profile },
            (resp: any) => {
              if (extApi.lastError) {
                console.warn("[SE Bridge] external sendMessage error:", extApi.lastError.message);
              } else {
                console.info("[SE Bridge] external sync response:", resp);
              }
            }
          );
        }
      } catch (err) {
        console.warn("[SE Bridge] getToken failed:", err);
      }
    };

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      if (event.data?.source === "SHADOW_EDGE_EXT" && event.data?.type === "BRIDGE_READY") {
        void sendToExtension(true);
      }
    };

    window.addEventListener("message", onMessage);
    void sendToExtension(true);
    const retry = window.setTimeout(() => void sendToExtension(true), 1500);

    return () => {
      cancelled = true;
      window.removeEventListener("message", onMessage);
      window.clearTimeout(retry);
    };
  }, [isLoaded, isSignedIn, getToken, user]);

  return null;
}