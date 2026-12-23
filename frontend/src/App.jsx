import React, { Suspense, lazy } from "react";
import { Routes, Route } from "react-router-dom";

import AppShell from "@/components/AppShell";
import ErrorBoundary from "@/components/ErrorBoundary";
import { FeedbackProvider } from "@/components/FeedbackProvider";
import PageFallback from "@/components/PageFallback";
import RequireAuth from "@/components/RequireAuth";

// Each page's code is loaded when it is first opened. AppShell has its own
// boundary, so the navigation stays while one does.
const LoginPage = lazy(() => import("@/components/LoginPage"));
const Dashboard = lazy(() => import("@/components/Dashboard"));
const ContactsPage = lazy(() => import("@/pages/ContactsPage"));
const ContactImport = lazy(() => import("@/components/ContactImport"));
const TemplatesPage = lazy(() => import("@/components/TemplatesPage"));
const CampaignsPage = lazy(() => import("@/pages/CampaignsPage"));
const OnboardingPage = lazy(() => import("@/pages/OnboardingPage"));
const SettingsPage = lazy(() => import("@/components/SettingsPage"));

export default function App() {
  return (
    <FeedbackProvider>
      <ErrorBoundary>
        <Suspense fallback={<PageFallback />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route element={<RequireAuth />}>
              <Route element={<AppShell />}>
                <Route path="/" element={<Dashboard />} />
                <Route path="/contacts" element={<ContactsPage />} />
                <Route path="/contacts/import" element={<ContactImport />} />
                <Route path="/templates" element={<TemplatesPage />} />
                <Route path="/campaigns" element={<CampaignsPage />} />
                <Route path="/onboarding" element={<OnboardingPage />} />
                <Route path="/settings" element={<SettingsPage />} />
              </Route>
            </Route>
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </FeedbackProvider>
  );
}
