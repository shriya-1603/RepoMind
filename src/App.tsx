import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import Layout from './components/Layout';
import RequireRepo from './components/RequireRepo';

// Lazy load pages for performance
const LandingPage   = lazy(() => import('./pages/LandingPage'));
const Dashboard     = lazy(() => import('./pages/Dashboard'));
const GraphExplorer = lazy(() => import('./pages/GraphExplorer'));
const SemanticSearch= lazy(() => import('./pages/SemanticSearch'));
const ImpactAnalysis= lazy(() => import('./pages/ImpactAnalysis'));
const AIOnboarding  = lazy(() => import('./pages/AIOnboarding'));
const CommitHistory = lazy(() => import('./pages/CommitHistory'));
const AuthPage      = lazy(() => import('./pages/AuthPage'));
const ProfilePage   = lazy(() => import('./pages/ProfilePage'));
const MyProfileRedirect = lazy(() => import('./pages/ProfilePage').then(m => ({ default: m.MyProfileRedirect })));

// ── Page Loading Fallback ─────────────────────────────────────────────────
const PageLoader: React.FC = () => (
  <div className="flex items-center justify-center h-full min-h-[400px] gap-4">
    <motion.div
      animate={{ rotate: 360 }}
      transition={{ duration: 2, repeat: Infinity, ease: 'linear' }}
      className="w-8 h-8 rounded-full border-2 border-transparent border-t-indigo-500 border-r-violet-500"
    />
    <div className="text-slate-500 text-sm">Loading module...</div>
  </div>
);

// ── Shared Page Transition Wrapper ────────────────────────────────────────
const PageTransition: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <motion.div
    initial={{ opacity: 0, y: 12, filter: 'blur(4px)' }}
    animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
    exit={{ opacity: 0, y: -12, filter: 'blur(4px)' }}
    transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
    className="h-full w-full"
  >
    {children}
  </motion.div>
);

// ── Animated Routes Container ─────────────────────────────────────────────
const AnimatedRoutes: React.FC = () => {
  const location = useLocation();

  return (
    <AnimatePresence mode="wait">
      <Routes location={location} key={location.pathname}>
        {/* Landing page - no layout shell */}
        <Route path="/" element={<LandingPage />} />
        <Route path="/login" element={<AuthPage key="login" mode="login" />} />
        <Route path="/signup" element={<AuthPage key="signup" mode="signup" />} />
        <Route path="/profile" element={<MyProfileRedirect />} />
        <Route path="/u/:username" element={
          <Layout>
            <Suspense fallback={<PageLoader />}>
              <PageTransition>
                <ProfilePage />
              </PageTransition>
            </Suspense>
          </Layout>
        } />

        {/* App pages - with layout */}
        <Route path="/dashboard" element={
          <Layout>
            <Suspense fallback={<PageLoader />}>
              <PageTransition>
                <Dashboard />
              </PageTransition>
            </Suspense>
          </Layout>
        } />
        <Route path="/graph" element={
          <Layout>
            <Suspense fallback={<PageLoader />}>
              <PageTransition>
                <RequireRepo feature="System Explorer" description="It maps your codebase into an interactive graph of subsystems, files and dependencies.">
                  <GraphExplorer />
                </RequireRepo>
              </PageTransition>
            </Suspense>
          </Layout>
        } />
        <Route path="/search" element={
          <Layout>
            <Suspense fallback={<PageLoader />}>
              <PageTransition>
                <RequireRepo feature="Semantic Search" description="It answers plain-English questions about your code with the exact files and functions involved.">
                  <SemanticSearch />
                </RequireRepo>
              </PageTransition>
            </Suspense>
          </Layout>
        } />
        <Route path="/impact" element={
          <Layout>
            <Suspense fallback={<PageLoader />}>
              <PageTransition>
                <RequireRepo feature="Impact Analysis" description="It shows everything that depends on a file or function before you change it.">
                  <ImpactAnalysis />
                </RequireRepo>
              </PageTransition>
            </Suspense>
          </Layout>
        } />
        <Route path="/onboard" element={
          <Layout>
            <Suspense fallback={<PageLoader />}>
              <PageTransition>
                <RequireRepo feature="AI Onboarding" description="It builds a guided walkthrough of your codebase, grounded in the actual code.">
                  <AIOnboarding />
                </RequireRepo>
              </PageTransition>
            </Suspense>
          </Layout>
        } />
        <Route path="/commits" element={
          <Layout>
            <Suspense fallback={<PageLoader />}>
              <PageTransition>
                <RequireRepo feature="Commit History" description="It shows the recent commits and the most frequently changed parts of your code.">
                  <CommitHistory />
                </RequireRepo>
              </PageTransition>
            </Suspense>
          </Layout>
        } />

        {/* Catch-all redirect */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AnimatePresence>
  );
};

// ── App Entry Point ───────────────────────────────────────────────────────
const App: React.FC = () => {
  return (
    <BrowserRouter>
      <Suspense fallback={<div className="bg-[#04050A] min-h-screen flex items-center justify-center"><PageLoader /></div>}>
        <AnimatedRoutes />
      </Suspense>
    </BrowserRouter>
  );
};

export default App;
