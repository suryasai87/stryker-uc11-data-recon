import { Compass } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";

export default function NotFound() {
  const { pathname } = useLocation();
  return (
    <div data-testid="not-found" className="pt-10">
      <h1 className="sr-only">Page not found</h1>
      <EmptyState icon={<Compass size={26} />} title="This page does not exist"
        message={<>Nothing lives at <span className="font-mono">{pathname}</span>. Pick a page from the sidebar.</>}
        action={<Link to="/" className="mt-2 text-ui-sm font-semibold text-primary hover:underline">Open the dashboard →</Link>} />
    </div>
  );
}
