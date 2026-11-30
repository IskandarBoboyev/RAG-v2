import { memo, useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { designRaw, fileForPath, renderTemplate, setNavigator, shellAside } from "../dc/runtime.js";

export function AppShell({ children }) {
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  setNavigator(navigate);
  return (
    <div className={"app-frame home-lock" + (pathname === "/reports" ? " report-lock" : "")} style={{ display: "flex", flexWrap: "nowrap", flex: "1 1 auto", minHeight: 0, height: "100%", width: "100%", color: "var(--text-primary)", fontFamily: "var(--app-font-family, Inter, system-ui, sans-serif)" }}>
      <Sidebar />
      <div key={pathname + search} className={"fade-in-up" + (pathname === "/reports" ? " report-pane" : "")} style={{ flex: "999 1 0", minWidth: 0, minHeight: 0, height: "100%", width: "100%", overflow: "hidden", display: pathname === "/tarjimon" || pathname === "/translate" ? "flex" : undefined }}>{children}</div>
    </div>
  );
}

const Sidebar = memo(function Sidebar() {
  const { pathname, search } = useLocation();
  const active = fileForPath(pathname, search);
  const html = useMemo(() => shellAside(designRaw("Main"), active), [active]);
  return renderTemplate(html, {});
});
