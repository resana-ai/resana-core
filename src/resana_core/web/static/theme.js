// Run before the stylesheets, even for visitors who have not signed in.
try {
  if (localStorage.getItem("resana.theme")==="light") document.documentElement.dataset.theme="light";
} catch { /* The default is usable with storage disabled. */ }
