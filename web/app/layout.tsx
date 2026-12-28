import type { Metadata } from "next";
import type { ReactNode } from "react";
import { ClerkProvider } from "@clerk/nextjs";
import "./globals.css";
import { ExtensionTokenBridge } from "@/src/components/ExtensionTokenBridge";

export const metadata: Metadata = {
  title: "Shadow Edge",
  description: "TradingView auto-journaling & execution hub",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: ReactNode;
}>) {
  return (
    <ClerkProvider>
      <html lang="en" className="dark bg-[#0c0b0a]">
        <body className="min-h-screen bg-[#0c0b0a] text-[#f5f2eb] antialiased">
          <ExtensionTokenBridge />
          {children}
        </body>
      </html>
    </ClerkProvider>
  );
}