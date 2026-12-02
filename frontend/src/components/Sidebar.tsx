"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  CheckSquare,
  FileText,
  GitCompare,
  LayoutDashboard,
  Menu,
  Search,
  X,
} from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/documents", label: "Document Workspace", icon: FileText },
  { href: "/review", label: "Document Review", icon: CheckSquare },
  { href: "/reconcile", label: "Reconciliation", icon: GitCompare },
  { href: "/search", label: "Intelligent Search", icon: Search },
  { href: "/monitoring", label: "System Monitoring", icon: Activity },
];

export function Sidebar() {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);

  const navLinks = (
    <nav className="p-3 space-y-1 flex-1">
      {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            onClick={() => setMobileOpen(false)}
            className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
              active
                ? "bg-indigo-50 text-indigo-700"
                : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            }`}
          >
            <Icon className="w-4 h-4 shrink-0" />
            <span>{label}</span>
          </Link>
        );
      })}
    </nav>
  );

  return (
    <>
      <div className="md:hidden fixed top-0 left-0 right-0 z-30 h-14 bg-white border-b border-slate-200 px-4 flex items-center justify-between">
        <div>
          <span className="text-xs font-semibold uppercase tracking-wider text-indigo-600">DocIntel</span>
          <span className="ml-2 text-sm font-bold text-slate-900">Platform</span>
        </div>
        <button
          type="button"
          aria-label="Toggle navigation menu"
          onClick={() => setMobileOpen((v) => !v)}
          className="p-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-100"
        >
          {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
        </button>
      </div>

      {mobileOpen && (
        <div
          className="md:hidden fixed inset-0 z-20 bg-slate-900/30 pt-14"
          onClick={() => setMobileOpen(false)}
        >
          <div
            className="w-64 bg-white h-full border-r border-slate-200 flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            {navLinks}
          </div>
        </div>
      )}

      <aside className="hidden md:flex w-64 shrink-0 border-r border-slate-200 bg-white min-h-screen flex-col">
        <div className="p-5 border-b border-slate-200">
          <div className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
            DocIntel Platform
          </div>
          <div className="text-sm font-bold text-slate-900 mt-1">
            Multilingual AI &amp; Reconciliation
          </div>
        </div>
        {navLinks}
        <div className="p-4 border-t border-slate-200 text-xs text-slate-500">
          Universal Engine + Financial Intelligence v1.0
        </div>
      </aside>
    </>
  );
}
