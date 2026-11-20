import "@fontsource/fira-sans/400.css";
import "@fontsource/fira-sans/500.css";
import "@fontsource/fira-sans/600.css";
import "@fontsource/fira-code/400.css";
import "@fontsource/fira-code/500.css";
import "@fontsource/rubik/500.css";
import "@fontsource/rubik/600.css";
import "@fontsource/rubik/700.css";
import "@fontsource/nunito-sans/400.css";
import "@fontsource/nunito-sans/700.css";
import "./styles/console.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import { Shell } from "./components/Shell";
import { CaseDetail } from "./pages/CaseDetail";
import { CasesPage } from "./pages/CasesPage";
import { CommandCenter } from "./pages/CommandCenter";
import { LaunchPage } from "./pages/LaunchPage";
import { ReviewQueue } from "./pages/ReviewQueue";
import { RunsPage } from "./pages/RunsPage";
import { BazaarLayout, ProductView, Storefront } from "./pages/bazaar/Bazaar";
import { PayRequest } from "./pages/bazaar/PayRequest";

function NotFound() {
  return (
    <div className="card empty">
      <h3>Page not found</h3>
      <Link to="/" className="btn">Back to Command Center</Link>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/bazaar" element={<BazaarLayout><Storefront /></BazaarLayout>} />
        <Route path="/bazaar/p/:productId" element={<BazaarLayout><ProductView /></BazaarLayout>} />
        <Route path="/bazaar/pay/:paymentRef" element={<BazaarLayout><PayRequest /></BazaarLayout>} />
        <Route path="/" element={<Shell><CommandCenter /></Shell>} />
        <Route path="/runs" element={<Shell><RunsPage /></Shell>} />
        <Route path="/runs/:runId" element={<Shell><RunsPage /></Shell>} />
        <Route path="/cases" element={<Shell><CasesPage /></Shell>} />
        <Route path="/cases/:caseId" element={<Shell><CaseDetail /></Shell>} />
        <Route path="/review" element={<Shell><ReviewQueue /></Shell>} />
        <Route path="/launch" element={<Shell><LaunchPage /></Shell>} />
        <Route path="*" element={<Shell><NotFound /></Shell>} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
