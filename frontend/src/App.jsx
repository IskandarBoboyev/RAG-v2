import { Navigate, Route, Routes } from "react-router-dom";
import { TARJIMON_URL } from "./dc/runtime.js";
import { AppShell } from "./layout/AppShell.jsx";
import { DcPage } from "./pages/DcPage.jsx";
import { PipelinePage } from "./pages/PipelinePage.jsx";

function TarjimonPage() {
  return (
    <iframe
      title="Tarjimon"
      src={TARJIMON_URL}
      style={{ flex: "1 1 auto", width: "100%", height: "100%", minHeight: 0, border: 0, display: "block", background: "#FFFFFF", overflow: "hidden" }}
    />
  );
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<DcPage name="Login" bare />} />
      <Route path="/" element={<DcPage name="Main" />} />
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
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
