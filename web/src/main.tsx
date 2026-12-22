import { StrictMode, Suspense, lazy } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { Loading } from './components/ui';
import './index.css';
import Home from './marketing/Home';
import MarketingLayout from './marketing/Layout';

const MarketingPages = lazy(() => import('./marketing/Pages'));
const App = lazy(() => import('./app/App'));

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <Suspense fallback={<div className="grid h-dvh place-items-center"><Loading /></div>}>
        <Routes>
          <Route path="/app/*" element={<App />} />
          <Route element={<MarketingLayout />}>
            <Route index element={<Home />} />
            <Route path="*" element={<MarketingPages />} />
          </Route>
        </Routes>
      </Suspense>
    </BrowserRouter>
  </StrictMode>,
);
