import type { ReactNode } from "react";
import { IBM_Plex_Mono, Inter } from "next/font/google";
import "./globals.css";
import { PRODUCT_NAME } from "@/lib/api";

// Inter for text, IBM Plex Mono for small labels. next/font downloads them when the app is built and serves them from our own server.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const plexMono = IBM_Plex_Mono({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-plex-mono", display: "swap" });

export const metadata = {
  title: PRODUCT_NAME,
  description: "AI-assisted technical screening.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${plexMono.variable}`}>
      {/* Browser extensions (dark mode, Grammarly and similar) change the page's body before React loads, which triggers a harmless
          "hydration" warning. This tells React to expect that on the body itself only; the rest of the page is still checked. */}
      <body suppressHydrationWarning>{children}</body>
    </html>
  );
}
