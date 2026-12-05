import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Fonts are bundled with the app and served from this computer: no font CDN.
import '@fontsource/noto-sans/400.css'
import '@fontsource/noto-sans/500.css'
import '@fontsource/noto-sans/600.css'
import '@fontsource/noto-sans/700.css'
import '@fontsource/noto-sans-mono/400.css'
import '@fontsource/noto-sans-mono/600.css'
import './styles.css'
import App from './App'

// Light by default, as the company app; a person's choice of dark is kept in this browser.
let theme = 'light'
try {
  theme = localStorage.getItem('theme') === 'dark' ? 'dark' : 'light'
} catch {
  /* storage blocked: light */
}
document.documentElement.dataset.theme = theme

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
