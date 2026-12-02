"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  CheckSquare,
  FileText,
  GitCompare,
  LayoutDashboard,
  Search,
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
  return (
    <aside className="w-64 shrink-0 border-r border-slate-200 bg-white min-h-screen flex flex-col">
      <div className="p-5 border-b border-slate-200">
        <div className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
          DocIntel Platform
        </div>
        <div className="text-sm font-bold text-slate-900 mt-1">
          Multilingual AI &amp; Reconciliation
        </div>
      </div>
      <nav className="p-3 space-y-1 flex-1">
        {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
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
      <div className="p-4 border-t border-slate-200 text-xs text-slate-500">
        Universal Engine + Financial Intelligence v1.0
      </div>
    </aside>
  );
}
