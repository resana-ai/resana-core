// The automation form: add and remove rows, show what belongs to the chosen trigger and action.
// Without this file every row is a plain field and empty ones are ignored.
(() => {
  const form = document.querySelector("[data-rule]");
  if (!form) return;
  const hide = (node, yes) => { node.toggleAttribute("data-ws-hidden", yes); };
  const fields = document.getElementById("rule-fields");

  function sync() {
    const kind = form.querySelector("[name=trigger]:checked").value;
    form.querySelectorAll("[data-for-trigger]").forEach((part) => hide(part, part.dataset.forTrigger !== kind));
    form.querySelectorAll(".ws-action").forEach((row) => {
      const type = row.querySelector("[name=act_type]").value;
      row.querySelectorAll("[data-for-action]").forEach((part) => hide(part, part.dataset.forAction !== type));
      row.querySelectorAll("[data-not-for-action]").forEach((part) => hide(part, part.dataset.notForAction === type));
    });
    const option = form.elements.event.selectedOptions[0];
    const names = (option?.dataset.fields || "").split(" ").filter(Boolean);
    fields.replaceChildren(...names.map((name) => { const o = document.createElement("option"); o.value = name; return o; }));
    const count = document.getElementById("rule-seen");
    if (count) count.textContent = option?.dataset.seen || "";
  }

  form.addEventListener("change", sync);
  form.addEventListener("click", (event) => {
    const add = event.target.closest("[data-add]");
    const drop = event.target.closest("[data-drop]");
    if (add) {
      const list = document.getElementById(add.dataset.add);
      if (list.children.length >= Number(add.dataset.most)) return;
      const row = document.getElementById(add.dataset.add + "-row").content.firstElementChild.cloneNode(true);
      list.append(row);
      sync();
      row.querySelector("input,select,textarea").focus();
    }
    if (drop) {
      const list = drop.closest("[data-list]");
      drop.closest("[data-item]").remove();
      sync();
      (list.querySelector("input,select") || list.parentElement.querySelector("[data-add]")).focus();
    }
  });
  sync();
})();
