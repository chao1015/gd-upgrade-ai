import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import './styles/index.css'
import 'katex/dist/katex.min.css'

const saved = localStorage.getItem('zb-theme')
document.documentElement.setAttribute('data-theme', saved === 'dark' ? 'dark' : 'light')

// PWA：HTTPS（或 localhost）下注册 Service Worker；注册失败不影响正常使用
if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => undefined)
  })
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
)
