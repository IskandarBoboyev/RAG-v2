import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { TARJIMON_URL } from "./dc/runtime.js";
import { AppShell } from "./layout/AppShell.jsx";
import { DcPage } from "./pages/DcPage.jsx";
import { PipelinePage } from "./pages/PipelinePage.jsx";
import { HeaderTools } from "./theme/HeaderTools.jsx";
import { ThemeProvider } from "./theme/ThemeContext.jsx";
import { ExecutiveDashboard } from "./ui-v2/ExecutiveDashboard.jsx";
import { GlobalAgent } from "./ui-v2/GlobalAgent.jsx";
import { PageAgentHost } from "./ui-v2/PageAgentHost.jsx";

function TarjimonPage() {
  return (
    <iframe
      title="Tarjimon"
      src={TARJIMON_URL}
      style={{ flex: "1 1 auto", width: "100%", height: "100%", minHeight: 0, border: 0, display: "block", background: "#FFFFFF", overflow: "hidden" }}
    />
  );
}

function UtilityBar() {
  const { pathname } = useLocation();
  if (pathname === "/" || pathname === "/login") return null;
  return (
    <header className="app-utility" data-app-utility>
      <Link className="rahbar-return" to="/">← Rahbar paneli</Link>
      <div className="app-chrome">
        <HeaderTools />
      </div>
    </header>
  );
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<DcPage name="Login" bare />} />
      <Route path="/" element={<ExecutiveDashboard />} />
      <Route path="/v1-home" element={<DcPage name="Main" />} />
      <Route path="/documents" element={<DcPage name="Main" />} />
      <Route path="/analyst" element={<DcPage name="Analyst" />} />
      <Route path="/reports" element={<DcPage name="Reports" />} />
      <Route path="/monitoring" element={<DcPage name="Inbox" />} />
      <Route path="/studio" element={<DcPage name="AIStudio" />} />
      <Route path="/denoise" element={<DcPage name="Denoise" />} />
      <Route path="/ocr" element={<DcPage name="OCR" />} />
      <Route path="/chat" element={<DcPage name="RagChat" />} />
      <Route path="/glossary" element={<DcPage name="Glossary" />} />
      <Route path="/admin" element={<DcPage name="Admin" />} />
      <Route path="/settings" element={<DcPage name="Settings" />} />
      <Route path="/material/:id" element={<DcPage name="Material" />} />
      <Route path="/pipeline" element={<AppShell><PipelinePage /></AppShell>} />
      <Route path="/tarjimon" element={<AppShell><TarjimonPage /></AppShell>} />
      <Route path="/translate" element={<AppShell><TarjimonPage /></AppShell>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function AppShellLayout() {
  const { pathname } = useLocation();
  const home = pathname === "/" || pathname === "/login";
  return (
    <div className={"app-root" + (home ? " is-home" : " is-inner")}>
      <UtilityBar />
      <div className="app-body">
        <AppRoutes />
      </div>
      <GlobalAgent />
      <PageAgentHost />
    </div>
  );
}

export function App() {
  return (
    <ThemeProvider>
      <AppShellLayout />
    </ThemeProvider>
  );
}
