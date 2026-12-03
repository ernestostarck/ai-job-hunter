// Punto de entrada: aplica el tema guardado (o el del sistema) antes de dibujar y monta la aplicación.
import React from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';
import { applyTheme } from './theme';
import { App } from './App';

applyTheme();
createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>);
