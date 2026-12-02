import type { Metadata } from "next";
import "./globals.css";
import { Sidebar } from "@/components/Sidebar";

export const metadata: Metadata = {
  title: "Multilingual AI Document Intelligence & Reconciliation Platform",
  description: "Universal Document Intelligence Engine with Financial Extraction, Validation & Reconciliation",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen flex bg-slate-50 text-slate-900">
        <Sidebar />
        <main className="flex-1 pt-20 p-4 sm:p-6 md:pt-8 md:p-8 max-w-7xl mx-auto w-full overflow-x-hidden">
          {children}
        </main>
      </body>
    </html>
  );
}
