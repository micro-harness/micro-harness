// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/main.tsx - React entrypoint for ZeroHarness Web UI.

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './tokens.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
