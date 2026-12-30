// Read every field of an application form: what it asks, whether it is required and what it holds.
// It only reads. Each field gets a number in `data-buddy`, which is how the helper finds it again.
() => {
  const clean = (t) => (t || "").replace(/\s+/g, " ").trim();
  const text = (el) => (el ? clean(el.innerText || el.textContent) : "");
  const shown = (el) => {
    const box = el.getBoundingClientRect(), style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== "hidden" && style.display !== "none";
  };
  const named = (ids) => clean((ids || "").split(/\s+/).map((id) => text(document.getElementById(id))).join(" "));
  const ownLabel = (el) => {
    const byId = el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
    if (byId && text(byId)) return text(byId);
    const around = el.closest("label");
    return around ? text(around) : "";
  };
  // The nearest heading-like text above the field, for forms that do not use <label for>.
  const above = (el) => {
    let node = el.parentElement;
    for (let step = 0; node && step < 7 && node.tagName !== "FORM" && node.tagName !== "BODY"; step++) {
      for (const label of node.querySelectorAll("legend, .application-label, label, [class*='label' i], [class*='question-title' i]")) {
        if (!label.contains(el) && text(label) && !label.querySelector("input, select, textarea")
            && (label.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) return text(label);
      }
      node = node.parentElement;
    }
    return "";
  };
  const single = (el) => {
    const inside = el.closest("label") && el.closest("label").querySelector(".application-label");
    return named(el.getAttribute("aria-labelledby")) || text(inside) || ownLabel(el) ||
      clean(el.getAttribute("aria-label")) || above(el) || clean(el.placeholder) || el.name || el.id;
  };
  const starred = (label) => /[*✱]\s*$/.test(label);
  const out = [], groups = new Map();
  let number = 0;
  for (const el of document.querySelectorAll("input, select, textarea")) {
    const type = (el.getAttribute("type") || el.tagName).toLowerCase();
    if (["hidden", "submit", "button", "image", "reset", "search"].includes(type) || el.disabled) continue;
    if (type === "file" ? false : ["radio", "checkbox"].includes(type)
        ? !(shown(el) || shown(el.closest("label") || el) || shown(el.parentElement)) : !shown(el)) continue;
    if (/captcha/i.test(el.name + el.id)) continue;
    // List boxes keep an invisible twin only so that the browser can say "required".
    if (el.getAttribute("aria-hidden") === "true" && !el.name && !el.id) continue;
    el.dataset.buddy = String(++number);
    const required = el.required || el.getAttribute("aria-required") === "true";
    if (type === "radio" || type === "checkbox") {
      const key = type + (el.name || el.id || number);
      const option = ownLabel(el) || clean(el.getAttribute("aria-label")) || clean(el.value);
      if (!groups.has(key)) {
        const box = el.closest("fieldset, [role=group], [role=radiogroup]");
        const title = (box && (text(box.querySelector("legend")) || named(box.getAttribute("aria-labelledby")) ||
          clean(box.getAttribute("aria-label")))) || above(el);
        const row = { ref: number, key: el.name || el.id, label: title || option, kind: type === "radio" ? "choice" : "choices",
          required: false, options: [], refs: [], value: [], box: true,
          must: !!box && box.getAttribute("aria-required") === "true" };
        groups.set(key, row);
        out.push(row);
      }
      const row = groups.get(key);
      row.options.push(option);
      row.refs.push(number);
      if (el.checked) row.value.push(option);
      row.required = row.required || row.must || required || starred(row.label);
      continue;
    }
    const label = single(el);
    const row = { ref: number, key: el.name || el.id, id: el.id, label, options: [], refs: [], box: false,
      required: required || starred(label) };
    if (type === "select") {
      const picked = el.selectedOptions[0];
      row.kind = "choice";
      row.options = [...el.options].filter((o) => o.value !== "").map((o) => clean(o.text));
      row.value = picked && picked.value !== "" ? [clean(picked.text)] : [];
    } else if (type === "file") {
      row.kind = "file";
      row.value = [...el.files].map((f) => f.name);
      row.near = clean((el.closest("[class*='upload' i], [role=group], .application-question, fieldset, div") || el).textContent).slice(0, 300);
    } else if (el.getAttribute("role") === "combobox" || el.getAttribute("aria-haspopup") === "listbox") {
      const box = el.closest("[class*='control' i], [class*='select' i]") || el.parentElement;
      const picked = [...box.querySelectorAll("[class*='single-value' i], [class*='singleValue' i], [class*='multi-value' i], [class*='multiValue' i]")];
      row.kind = "choice";
      row.list = true;
      row.value = picked.length ? picked.map(text) : el.value ? [el.value] : [];
    } else {
      row.kind = type === "textarea" ? "long" : "text";
      row.password = type === "password";
      row.value = el.value ? [el.value] : [];
    }
    out.push(row);
  }
  return out;
}
