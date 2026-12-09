import type { LucideIcon } from "lucide-react";
import { Bell, ClipboardCheck, Database, FileSearch, GitPullRequestArrow, History, LayoutDashboard, PlugZap, Settings2, ShieldCheck, Waypoints, Workflow } from "lucide-react";

export interface NavItem { path: string; label: string; icon: LucideIcon; testId: string }
export interface NavSection { id: string; label: string; items: NavItem[] }

/** Sidebar order — How It Works first (the intro); the reconciliation dashboard is the home route "/". */
export const NAV: NavSection[] = [
  { id: "overview", label: "Overview", items: [
    { path: "/how-it-works", label: "How It Works", icon: Workflow, testId: "how-it-works" },
    { path: "/", label: "Reconciliation Dashboard", icon: LayoutDashboard, testId: "dashboard" },
  ] },
  { id: "investigate", label: "Investigate", items: [
    { path: "/results", label: "Results Explorer", icon: FileSearch, testId: "results" },
    { path: "/datasets", label: "Datasets", icon: Database, testId: "datasets" },
    { path: "/runs", label: "Runs & History", icon: History, testId: "runs" },
    { path: "/triage", label: "Failure Triage", icon: ClipboardCheck, testId: "triage" },
  ] },
  { id: "configure", label: "Configure", items: [
    { path: "/config", label: "Metadata & Rules", icon: Settings2, testId: "config" },
    { path: "/onboarding", label: "Onboard a Table", icon: PlugZap, testId: "onboarding" },
    { path: "/changes", label: "Change Requests", icon: GitPullRequestArrow, testId: "changes" },
  ] },
  { id: "platform", label: "Platform", items: [
    { path: "/notifications", label: "Notifications", icon: Bell, testId: "notifications" },
    { path: "/data-model", label: "Data Model", icon: Waypoints, testId: "data-model" },
    { path: "/admin", label: "Admin & Demo", icon: ShieldCheck, testId: "admin" },
  ] },
];

export function isActive(itemPath: string, pathname: string): boolean {
  if (itemPath === "/") return pathname === "/";
  return pathname === itemPath || pathname.startsWith(`${itemPath}/`);
}
