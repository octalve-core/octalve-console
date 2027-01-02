import "./globals.css";
import type { Metadata } from "next";
import { Inter } from "next/font/google";
import type { ReactNode } from "react";
import { AuthProvider } from "@/context/AuthContext";
import { LocaleProvider } from "@/lib/i18n/LocaleProvider";

// Same variable typeface as the public Octalve Cloud site.
const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
  weight: "variable"
});

export const metadata: Metadata = {
  title: "Octalve Console",
  description: "Premium hosting business OS for Octalve Cloud.",
  robots: { index: false, follow: false }
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body className="font-sans font-normal">
        <AuthProvider><LocaleProvider>{children}</LocaleProvider></AuthProvider>
      </body>
    </html>
  );
}
