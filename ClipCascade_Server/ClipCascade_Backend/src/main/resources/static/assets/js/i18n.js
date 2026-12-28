/*
 * Language for every web page. Follows the browser until the user picks one.
 * Mark up static text with data-i18n="key" and attributes with
 * data-i18n-attr="placeholder:key;aria-label:key". Text is always set as text, never HTML.
 */
(function () {
  "use strict";
  const strings = window.ClipCascadeStrings;
  const storageKey = "clipcascade-language";
  const root = document.documentElement;
  const languages = [
    { code: "vi", label: "VI", name: "Tiếng Việt" },
    { code: "en", label: "EN", name: "English" },
  ];

  let language = /^vi\b/i.test(navigator.language || "") ? "vi" : "en";
  try {
    const saved = window.localStorage.getItem(storageKey);
    if (strings[saved]) language = saved;
  } catch (error) {
    // The switch still works for this page when browser storage is unavailable.
  }

  function t(key, vars) {
    const text = strings[language][key] ?? strings.en[key] ?? key;
    if (!vars) return text;
    return text.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
  }
  const tn = (key, count, vars) => t(`${key}.${count === 1 ? "one" : "other"}`, { count, ...vars });

  function apply(scope = document) {
    // A page can fill a {placeholder} with a data attribute of the same name.
    for (const node of scope.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n, node.dataset);
    for (const node of scope.querySelectorAll("[data-i18n-attr]")) {
      for (const pair of node.dataset.i18nAttr.split(";")) {
        const [attribute, key] = pair.split(":");
        node.setAttribute(attribute.trim(), t(key.trim()));
      }
    }
  }

  function setLanguage(next) {
    if (!strings[next] || next === language) return;
    language = next;
    try {
      window.localStorage.setItem(storageKey, next);
    } catch (error) {
      // Keep the choice for this page only.
    }
    root.lang = next;
    apply();
    updateSwitches();
    document.dispatchEvent(new CustomEvent("clipcascade:language"));
  }

  function updateSwitches() {
    for (const button of document.querySelectorAll("[data-language]")) {
      button.setAttribute("aria-pressed", String(button.dataset.language === language));
    }
  }

  function renderSwitches() {
    for (const holder of document.querySelectorAll("[data-language-switch]")) {
      holder.classList.add("segmented");
      holder.setAttribute("role", "group");
      for (const { code, label, name } of languages) {
        const button = document.createElement("button");
        button.type = "button";
        button.lang = code;
        button.textContent = label;
        button.title = name;
        button.setAttribute("aria-label", name);
        button.dataset.language = code;
        button.addEventListener("click", () => setLanguage(code));
        holder.append(button);
      }
    }
    updateSwitches();
  }

  root.lang = language;
  // The HTML holds the English text. Hide it for the moment before it is translated.
  if (language !== "en") root.style.visibility = "hidden";
  document.addEventListener("DOMContentLoaded", () => {
    try {
      renderSwitches();
      apply();
    } finally {
      root.style.visibility = "";
    }
  });

  window.ClipCascadeI18n = {
    t, tn, apply, setLanguage,
    get language() { return language; },
    /** For dates and numbers. Some browsers report a language that Intl does not accept. */
    get locale() {
      if (language === "vi") return "vi-VN";
      return /^en(-[A-Z]{2})?$/.test(navigator.language) ? navigator.language : "en-GB";
    },
  };
})();
