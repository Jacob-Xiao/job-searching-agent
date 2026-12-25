(() => {
  const drawer = document.getElementById("drawer");
  const sidebar = document.getElementById("sidebar");
  const narrow = matchMedia("(max-width: 1160px)");
  const opener = document.querySelector(".open-nav");
  const collapse = sidebar.querySelector("[data-sidebar]");
  const restore = () => {
    drawer.close();
    drawer.before(sidebar);
  };
  opener.addEventListener("click", () => {
    if (narrow.matches) {
      drawer.append(sidebar);
      drawer.showModal();
      revealCurrent();
    } else {
      document.body.classList.remove("collapsed");
      collapse.focus();
      revealCurrent();
    }
  });
  collapse.addEventListener("click", () => {
    if (drawer.open) return restore();
    document.body.classList.add("collapsed");
    opener.focus();
  });
  drawer.addEventListener("close", () => drawer.before(sidebar));
  drawer.addEventListener("click", event => {
    if (event.target === drawer || event.target.closest("a")) restore();
  });
  narrow.addEventListener("change", restore);

  document.querySelector("[data-reopen]")?.showPopover();
  const list = document.getElementById("local");
  // Store only a one-use scroll offset, never the query or a job identifier.
  list?.addEventListener("click", event => {
    if (event.target.closest(".item") && !event.metaKey && !event.ctrlKey) {
      try { sessionStorage.setItem("jobs-scroll", String(list.scrollTop)); } catch {}
    }
  });
  let offset = 0;
  try {
    if (location.hash === "#detail") offset = Number(sessionStorage.getItem("jobs-scroll"));
    sessionStorage.removeItem("jobs-scroll");
  } catch {}
  const active = document.querySelector(".item[aria-current]");
  const phone = matchMedia("(max-width: 850px)");
  function focusPage() {
    if (location.hash === "#detail" && phone.matches) {
      document.getElementById("detail")?.focus({preventScroll: true});
    } else if (active) {
      if (offset) list.scrollTop = offset;
      active.scrollIntoView({block: "nearest"});
      if (location.hash === "#local") active.focus({preventScroll: true});
    }
  }
  if (active) {
    focusPage();
    window.addEventListener("hashchange", focusPage);
    phone.addEventListener("change", focusPage);
  }

  const history = document.getElementById("history");
  const rows = history.querySelector(".session-list");
  const current = document.getElementById("current-session");
  const pending = history.querySelector("[data-pending]");
  const menu = document.getElementById("session-menu");
  const dialog = document.getElementById("session-dialog");
  const editor = dialog.querySelector("form");
  const name = editor.elements.namedItem("name");
  const confirm = editor.querySelector(".primary");
  const cancel = editor.querySelector(".outline");
  const error = editor.querySelector("[data-session-error]");
  let target;

  function revealCurrent() {
    const row = rows.querySelector(".searching") || current;
    if (row && row.offsetWidth) row.scrollIntoView({block:"nearest"});
  }
  const notice = history.querySelector(".history-merge");
  if (notice) {
    notice.querySelector("button").addEventListener("click", () => {
      notice.remove();
      current?.querySelector("a")?.focus({preventScroll:true});
    });
    if (narrow.matches && document.querySelector(".results")) opener.click();
    notice.scrollIntoView({block:"nearest"});
  } else {
    revealCurrent();
  }
  const today = new Intl.DateTimeFormat("sv-SE", {timeZone:"Asia/Shanghai"}).format(new Date());
  const times = rows.querySelectorAll("time");
  const minutes = new Set();
  const repeated = new Set();
  for (const time of times) {
    const minute = time.title.slice(0, 16);
    if (minutes.has(minute)) repeated.add(minute);
    minutes.add(minute);
  }
  for (const time of times) {
    const minute = time.title.slice(0, 16);
    const day = minute.startsWith(today) ? "" : time.title.slice(5, 10) + "\n";
    time.textContent = day + time.title.slice(11, repeated.has(minute) ? 19 : 16);
  }
  rows.addEventListener("click", event => {
    const button = event.target.closest("[data-session-menu]");
    if (!button || confirm.disabled) return;
    target = button.closest(".session-row");
    target.classList.add("managing");
    button.setAttribute("aria-expanded", "true");
    menu.showPopover();
    const rect = button.getBoundingClientRect();
    const y = rect.bottom + menu.offsetHeight < innerHeight ? rect.bottom : rect.top - menu.offsetHeight;
    menu.style.left = Math.max(8, rect.right - menu.offsetWidth) + "px";
    menu.style.top = Math.max(8, y) + "px";
    menu.querySelector("button").focus({preventScroll:true});
  });
  menu.addEventListener("beforetoggle", event => {
    if (event.newState === "closed") {
      target?.classList.remove("managing");
      target?.querySelector("button").setAttribute("aria-expanded", "false");
    }
  });
  menu.addEventListener("click", event => {
    const action = event.target.closest("[data-manage]")?.dataset.manage;
    if (!action) return;
    menu.hidePopover();
    const deleting = action === "delete";
    const title = target.querySelector("b").textContent;
    document.getElementById("session-heading").textContent = deleting ? "删除会话？" : "重命名会话";
    editor.querySelector("[data-rename]").hidden = deleting;
    editor.querySelector("[data-delete]").hidden = !deleting;
    editor.querySelector("strong").textContent = title;
    name.disabled = deleting;
    name.value = Array.from(title).slice(0, 40).join("");
    confirm.value = action;
    confirm.textContent = deleting ? "删除" : "保存";
    error.hidden = true;
    dialog.showModal();
    if (deleting) cancel.focus();
    else { name.focus(); name.select(); }
  });
  for (const button of editor.querySelectorAll("[data-cancel]")) {
    button.addEventListener("click", () => dialog.close());
  }
  dialog.addEventListener("close", () => target?.querySelector("button").focus());
  editor.addEventListener("submit", async event => {
    event.preventDefault();
    if (confirm.disabled) return;
    const row = target;
    const link = row.querySelector("a");
    const body = new URLSearchParams(new FormData(editor));
    body.set("action", confirm.value);
    confirm.disabled = true;
    try {
      const response = await fetch(new URL("manage/", link.href), {method:"POST", body});
      if (response.status === 404) return location.replace("/");
      const data = await response.json();
      if (!response.ok) {
        error.textContent = data.error;
        error.hidden = false;
        return;
      }
      dialog.close();
      if (data.next) {
        if (row === current) return location.replace(data.next);
        row.remove();
        history.hidden = !rows.querySelector("[data-session-id]") && pending.hidden;
      } else {
        row.querySelector("b").textContent = link.title = data.name;
        row.querySelector("button").setAttribute("aria-label", data.name + "的更多操作");
        if (row === current) {
          document.querySelector(".bar-title").textContent = data.name;
          document.title = data.name + " · 寻岗 · Job Scout";
        }
      }
    } catch {
      error.textContent = "未能确认操作结果，请刷新后重试。";
      error.hidden = false;
    } finally {
      confirm.disabled = false;
    }
  });

  // Keep the current result and its position while a new search is pending.
  const searches = document.querySelectorAll("form[data-search]");
  const activePage = sidebar.querySelector('a[aria-current="page"]');
  const original = pending.querySelector("b").textContent;
  function showSession(title) {
    if (title) {
      pending.hidden = history.hidden = false;
      pending.querySelector("b").textContent = title;
      history.classList.add("starting");
      activePage?.removeAttribute("aria-current");
      rows.scrollTop = 0;
    } else if (current?.matches("[data-session-id]")) {
      current.querySelector("small span").textContent = "搜索中";
      current.classList.add("searching");
      revealCurrent();
      return;
    } else if (!original) return;
    pending.classList.add("searching");
    pending.querySelector("small span").textContent = "搜索中";
  }
  for (const form of searches) {
    form.addEventListener("submit", event => {
      if (form.ariaBusy === "true") return event.preventDefault();
      form.ariaBusy = "true";
      const progress = document.getElementById("progress");
      progress.hidden = false;
      if (form.querySelector("input[name=q],input[name=text]") || event.submitter?.name === "q") {
        progress.textContent = "正在理解你的需求…";
        return;
      }
      progress.textContent = "正在搜索岗位…";
      const city = form.elements.namedItem("city");
      if (city) {
        const place = city.value ? city.selectedOptions[0].textContent : "";
        const role = form.elements.namedItem("role").value.trim();
        showSession(place + role || form.elements.namedItem("skill").value || "组合筛选");
      } else showSession();
    });
  }
  window.addEventListener("pageshow", () => {
    for (const row of rows.querySelectorAll(".searching")) {
      row.classList.remove("searching");
      row.querySelector("small span").textContent = "已完成";
    }
    pending.hidden = !original;
    pending.querySelector("b").textContent = original;
    history.classList.remove("starting");
    history.hidden = !rows.querySelector("[data-session-id]") && !original;
    activePage?.setAttribute("aria-current", "page");
    for (const form of searches) form.removeAttribute("aria-busy");
    const progress = document.getElementById("progress");
    if (progress) progress.hidden = true;
  });
})();

// Web results and the combined library share the current bookmark scope.
(() => {
  const toast = document.getElementById("favorite-toast");
  if (!toast) return;
  const message = toast.querySelector("span");
  const option = toast.querySelector("button");
  const forms = document.querySelectorAll("form[data-bookmark]");
  const guestCount = document.querySelector(".guest-count span");
  const tabs = document.querySelectorAll(".favorite-tabs button");
  const cards = document.querySelectorAll(".favorites article");
  let filter = "all";
  let timeout;
  let busy = false;

  function applyFilter() {
    if (!tabs.length && !guestCount) return;
    const counts = {all:0, local:0, web:0};
    for (const card of cards) {
      const kind = card.dataset.kind;
      if (!card.hasAttribute("data-removed")) {
        counts.all++;
        counts[kind]++;
      }
      card.hidden = card.hasAttribute("data-removed") || (filter !== "all" && filter !== kind);
    }
    if (guestCount) guestCount.textContent = counts.web;
    for (const tab of tabs) {
      tab.setAttribute("aria-pressed", String(tab.dataset.filter === filter));
      tab.querySelector("span").textContent = counts[tab.dataset.filter];
    }
    document.querySelector(".favorites .empty").hidden = counts[filter] !== 0;
  }
  for (const tab of tabs) tab.addEventListener("click", () => {
    filter = tab.dataset.filter;
    applyFilter();
  });
  applyFilter();

  function notify(text, label, handler) {
    clearTimeout(timeout);
    toast.hidden = false;
    message.textContent = text;
    option.textContent = label;
    option.onclick = handler;
    timeout = setTimeout(() => { toast.hidden = true; }, 6500);
  }

  async function submit(form, token) {
    if (busy) return;
    busy = true;
    const body = new URLSearchParams(new FormData(form));
    if (token) {
      body.set("action", "undo");
      body.set("token", token);
    }
    const card = form.closest("article");
    const button = form.querySelector("button");
    const removing = body.get("action") === "remove";
    form.setAttribute("aria-busy", "true");
    option.disabled = true;
    button.disabled = true;
    try {
      const response = await fetch(form.getAttribute("action"), {
        method:"POST", body, headers:{"Accept":"application/json"}
      });
      if (response.redirected) return location.assign(response.url);
      if (!response.ok) throw new Error();
      const data = await response.json();
      document.querySelector("[data-favorite-total]").textContent = data.total;
      form.elements.namedItem("id").value = data.id || "";
      if (card) {
        card.toggleAttribute("data-removed", removing);
        const local = card.querySelector("[data-open-local]");
        if (local && data.id) local.setAttribute("action", local.getAttribute("action").replace(/[^/]+$/, data.id));
        applyFilter();
      } else {
        form.elements.namedItem("action").value = removing ? "add" : "remove";
        button.setAttribute("aria-pressed", String(!removing));
        button.querySelector("span").textContent = removing ? "收藏" : "已收藏";
      }
      if (removing) {
        notify("已取消收藏", "撤销", () => submit(form, data.undo));
      } else if (token) {
        toast.hidden = true;
      } else {
        notify(toast.hasAttribute("data-guest") ? "已收藏 · 仅此浏览器可见" : "已收藏到「收藏的岗位」", "查看", () => location.assign(document.querySelector(".favorites-link").href));
      }
    } catch {
      notify("未能确认收藏状态，请刷新后重试。", "刷新", () => location.reload());
    } finally {
      busy = false;
      form.removeAttribute("aria-busy");
      button.disabled = option.disabled = false;
      if (card && removing && card.hidden) option.focus({preventScroll:true});
      if (token && toast.hidden) button.focus({preventScroll:true});
    }
  }
  for (const form of forms) form.addEventListener("submit", event => {
    event.preventDefault();
    submit(form);
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted && (forms.length || tabs.length || guestCount)) location.reload();
  });
})();
