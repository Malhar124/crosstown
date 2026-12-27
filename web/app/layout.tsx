import type { Metadata, Viewport } from "next";
import { Chakra_Petch, Goldman } from "next/font/google";
import type { ReactNode } from "react";
import "./globals.css";

const goldman = Goldman({ weight: ["400", "700"], subsets: ["latin"], variable: "--font-goldman" });
const chakra = Chakra_Petch({ weight: ["500", "600", "700"], subsets: ["latin"], variable: "--font-chakra" });

export const metadata: Metadata = {
  // The app runs only on this computer, so this is also the address of the preview image.
  metadataBase: new URL("http://localhost:3000"),
  title: { default: "Crosstown", template: "%s | Crosstown" },
  description: "Chat that sends easy questions to a local model and hard questions to a cloud model.",
  openGraph: { siteName: "Crosstown", type: "website" },
  twitter: { card: "summary_large_image" },
};
export const viewport: Viewport = { themeColor: "#0b0b0a" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${goldman.variable} ${chakra.variable}`}>
      <body>{children}</body>
    </html>
  );
}
