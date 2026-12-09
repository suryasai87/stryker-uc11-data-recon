import { lazy } from "react";
import { RouteObject } from "react-router-dom";
import { Layout } from "./shell/Layout";

// Every page is a lazy chunk; Layout wraps each in an ErrorBoundary (reset on navigation) + Suspense.
const HowItWorks = lazy(() => import("./pages/how-it-works/HowItWorks"));
const Dashboard = lazy(() => import("./pages/dashboard/Dashboard"));
const Results = lazy(() => import("./pages/results/Results"));
const Datasets = lazy(() => import("./pages/datasets/Datasets"));
const DatasetDetail = lazy(() => import("./pages/datasets/DatasetDetail"));
const Runs = lazy(() => import("./pages/runs/Runs"));
const Triage = lazy(() => import("./pages/triage/Triage"));
const Config = lazy(() => import("./pages/config/Config"));
const Changes = lazy(() => import("./pages/config/Changes"));
const Onboarding = lazy(() => import("./pages/onboarding/Onboarding"));
const Notifications = lazy(() => import("./pages/notifications/Notifications"));
const DataModel = lazy(() => import("./pages/data-model/DataModel"));
const Admin = lazy(() => import("./pages/admin/Admin"));
const NotFound = lazy(() => import("./pages/NotFound"));

export const PAGE_ROUTES: RouteObject[] = [
  { index: true, element: <Dashboard /> },
  { path: "how-it-works", element: <HowItWorks /> },
  { path: "results", element: <Results /> },
  { path: "datasets", element: <Datasets /> },
  { path: "datasets/:datasetId", element: <DatasetDetail /> },
  { path: "runs", element: <Runs /> },
  { path: "triage", element: <Triage /> },
  { path: "config", element: <Config /> },
  { path: "changes", element: <Changes /> },
  { path: "onboarding", element: <Onboarding /> },
  { path: "notifications", element: <Notifications /> },
  { path: "data-model", element: <DataModel /> },
  { path: "admin", element: <Admin /> },
  { path: "*", element: <NotFound /> },
];

export const ROUTES: RouteObject[] = [{ path: "/", element: <Layout />, children: PAGE_ROUTES }];
