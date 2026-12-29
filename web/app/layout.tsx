import type { Metadata, Viewport } from "next";
import { Chakra_Petch, Goldman } from "next/font/google";
import { connection } from "next/server";
import type { ReactNode } from "react";
import "./globals.css";

const goldman = Goldman({ weight: ["400", "700"], subsets: ["latin"], variable: "--font-goldman" });
const chakra = Chakra_Petch({ weight: ["500", "600", "700"], subsets: ["latin"], variable: "--font-chakra" });

export const metadata: Metadata = {
  // The address of the preview image.
  metadataBase: new URL(process.env.CROSSTOWN_WEB_ORIGIN ?? "http://localhost:3000"),
  title: { default: "Crosstown", template: "%s | Crosstown" },
  description: "Chat that sends easy questions to a small model and hard questions to a larger one.",
  openGraph: { siteName: "Crosstown", type: "website" },
  twitter: { card: "summary_large_image" },
};
export const viewport: Viewport = { themeColor: "#0b0b0a" };

export default async function RootLayout({ children }: { children: ReactNode }) {
  await connection(); // a page from the build has no value for its scripts: see `proxy.ts`
  return (
    <html lang="en" className={`${goldman.variable} ${chakra.variable}`}>
      <body>{children}</body>
    </html>
  );
}
