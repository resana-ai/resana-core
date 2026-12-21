// Only retain the selected row on this browser history entry. Resolve against
// fresh, authorized results when the person goes back, even after a reorder.
(() => {
  const results = document.querySelector(".ws-result-grid");
  if (!results) return;

  results.addEventListener("click", event => {
    const row = event.target.closest("a[data-result]");
    if (!row || event.defaultPrevented || event.button !== 0 ||
        event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    history.replaceState({...history.state, workspaceResult: row.dataset.result}, "");
  });

  window.addEventListener("pageshow", event => {
    const key = history.state?.workspaceResult;
    if (!key) return;
    if (!event.persisted && performance.getEntriesByType("navigation")[0]?.type !== "back_forward") return;
    const row = Array.from(results.querySelectorAll("a[data-result]"))
      .find(item => item.dataset.result === key);
    if (!row) return;
    row.focus({preventScroll: true});
    requestAnimationFrame(() => row.scrollIntoView({block: "nearest", inline: "nearest"}));
  });
})();
