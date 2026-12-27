import type { Metadata, Viewport } from "next";
import { Chakra_Petch, Goldman } from "next/font/google";
import type { ReactNode } from "react";
import "./globals.css";

const goldman = Goldman({ weight: ["400", "700"], subsets: ["latin"], variable: "--font-goldman" });
const chakra = Chakra_Petch({ weight: ["500", "600", "700"], subsets: ["latin"], variable: "--font-chakra" });

export const metadata: Metadata = {
  title: "Crosstown",
  description: "Chat that sends each question to a local model or a cloud model",
};
export const viewport: Viewport = { themeColor: "#0b0b0a" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${goldman.variable} ${chakra.variable}`}>
      <body>{children}</body>
    </html>
  );
}
