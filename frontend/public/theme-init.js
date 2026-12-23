// Applies the saved theme before first paint (no flash). A separate file, not inline, so the CSP can forbid inline scripts.
try {
  var t = localStorage.getItem('theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
  document.documentElement.classList.toggle('dark', t === 'dark')
} catch (e) {}
