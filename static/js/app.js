/* 全局工具：城市切换、接口请求、提示、时钟、数据同步 */
(function () {
  const cities = window.__CITIES__ || [];
  const storageKey = "airscope.city";
  let current = localStorage.getItem(storageKey);
  if (!cities.includes(current)) current = cities[0] || "";

  const select = document.getElementById("citySelect");
  if (select) {
    select.value = current;
    select.addEventListener("change", function (event) {
      setCity(event.target.value);
    });
  }

  /* 城市选择面板：省份分组可折叠 + 关键词过滤 */
  const picker = document.getElementById("cityPicker");
  const trigger = document.getElementById("cityTrigger");
  const triggerText = document.getElementById("cityTriggerText");
  const panel = document.getElementById("cityPanel");
  const searchInput = document.getElementById("citySearch");
  const cityList = document.getElementById("cityList");

  function syncPicker() {
    if (triggerText) triggerText.textContent = current || "选择城市";
    if (trigger) trigger.title = current || "";
    if (!cityList) return;
    cityList.querySelectorAll(".city-option").forEach(function (node) {
      node.classList.toggle("is-active", node.dataset.city === current);
    });
  }

  function filterCities(keyword) {
    if (!cityList) return;
    const query = (keyword || "").trim();
    cityList.querySelectorAll(".city-group").forEach(function (group) {
      let visible = 0;
      group.querySelectorAll(".city-option").forEach(function (option) {
        const hit = !query || option.dataset.city.indexOf(query) !== -1;
        option.hidden = !hit;
        if (hit) visible += 1;
      });
      group.hidden = visible === 0;
      if (query) group.classList.toggle("is-open", visible > 0);
    });
  }

  function openPanel() {
    if (!panel || !picker) return;
    panel.hidden = false;
    picker.classList.add("is-open");
    if (trigger) trigger.setAttribute("aria-expanded", "true");
    if (searchInput) {
      searchInput.value = "";
      filterCities("");
    }
    const active = cityList && cityList.querySelector(".city-option.is-active");
    if (active) {
      const group = active.closest(".city-group");
      if (group) group.classList.add("is-open");
      active.scrollIntoView({ block: "center" });
    }
  }

  function closePanel() {
    if (!panel || !picker) return;
    panel.hidden = true;
    picker.classList.remove("is-open");
    if (trigger) trigger.setAttribute("aria-expanded", "false");
  }

  function pickCity(name) {
    closePanel();
    if (select) {
      select.value = name;
      select.dispatchEvent(new Event("change"));
    } else {
      setCity(name);
    }
  }

  if (trigger && panel) {
    trigger.addEventListener("click", function () {
      if (panel.hidden) openPanel();
      else closePanel();
    });
  }
  if (searchInput) {
    searchInput.addEventListener("input", function () {
      filterCities(searchInput.value);
    });
    searchInput.addEventListener("keydown", function (event) {
      if (event.key !== "Enter") return;
      const first = cityList && cityList.querySelector(".city-option:not([hidden])");
      if (first) pickCity(first.dataset.city);
    });
  }
  if (cityList) {
    cityList.addEventListener("click", function (event) {
      const head = event.target.closest(".city-group-head");
      if (head) {
        head.parentElement.classList.toggle("is-open");
        return;
      }
      const option = event.target.closest(".city-option");
      if (option) pickCity(option.dataset.city);
    });
  }
  document.addEventListener("click", function (event) {
    if (picker && !picker.contains(event.target)) closePanel();
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closePanel();
  });
  window.addEventListener("city-change", syncPicker);
  syncPicker();

  function setCity(name) {
    if (!name || name === current) return;
    current = name;
    localStorage.setItem(storageKey, name);
    window.dispatchEvent(new CustomEvent("city-change", { detail: name }));
  }

  function city() {
    return current;
  }

  function buildQuery(params) {
    if (!params) return "";
    const search = new URLSearchParams();
    Object.keys(params).forEach(function (key) {
      const value = params[key];
      if (value !== undefined && value !== null && value !== "") search.append(key, value);
    });
    const text = search.toString();
    return text ? "?" + text : "";
  }

  async function request(url, options) {
    const response = await fetch(url, options);
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (!response.ok) {
      const detail = (payload && (payload.detail || payload.message)) || "请求失败 " + response.status;
      throw new Error(detail);
    }
    return payload;
  }

  function api(path, params) {
    return request(path + buildQuery(params));
  }

  function post(path, body) {
    return request(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
  }

  function toast(message, type) {
    const host = document.getElementById("toastHost");
    if (!host) return;
    const node = document.createElement("div");
    node.className = "toast" + (type ? " is-" + type : "");
    node.textContent = message;
    host.appendChild(node);
    setTimeout(function () {
      node.style.opacity = "0";
      node.style.transform = "translateY(6px)";
      node.style.transition = "all .25s ease";
      setTimeout(function () {
        node.remove();
      }, 260);
    }, type === "error" ? 5200 : 3200);
  }

  function format(value, digits) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "--";
    const number = Number(value);
    return digits === undefined ? String(number) : number.toFixed(digits);
  }

  function clockTick() {
    const node = document.getElementById("clock");
    if (!node) return;
    const now = new Date();
    const pad = function (value) {
      return String(value).padStart(2, "0");
    };
    node.textContent =
      now.getFullYear() + "-" + pad(now.getMonth() + 1) + "-" + pad(now.getDate()) +
      " " + pad(now.getHours()) + ":" + pad(now.getMinutes()) + ":" + pad(now.getSeconds());
  }
  clockTick();
  setInterval(clockTick, 1000);

  const syncBtn = document.getElementById("syncBtn");
  if (syncBtn) {
    syncBtn.addEventListener("click", async function () {
      if (syncBtn.disabled) return;
      const label = syncBtn.querySelector("span");
      const original = label ? label.textContent : "";
      syncBtn.disabled = true;
      if (label) label.textContent = "同步中...";
      try {
        const result = await post("/api/sync/", { days: 7, cities: [current] });
        const first = (result.results || [])[0] || {};
        toast(first.city + " 数据同步完成，写入 " + (first.records || 0) + " 条记录", "success");
        window.dispatchEvent(new CustomEvent("data-synced", { detail: current }));
      } catch (error) {
        toast("同步失败：" + error.message, "error");
      } finally {
        syncBtn.disabled = false;
        if (label) label.textContent = original;
      }
    });
  }

  const placeModal = document.getElementById("placeModal");
  const placeInput = document.getElementById("placeInput");
  const placeResults = document.getElementById("placeResults");
  const placeBtn = document.getElementById("placeBtn");
  const placeClose = document.getElementById("placeClose");
  const placeSearchBtn = document.getElementById("placeSearchBtn");

  function closePlace() {
    if (placeModal) placeModal.classList.remove("is-open");
  }

  function openPlace() {
    if (!placeModal) return;
    placeModal.classList.add("is-open");
    if (placeInput) {
      placeInput.value = "";
      placeInput.focus();
    }
    if (placeResults) {
      placeResults.innerHTML = '<p class="place-hint">输入 2 个以上汉字开始搜索，例如「义乌」「周庄镇」「喀什」</p>';
    }
  }

  function renderPlaces(places) {
    if (!placeResults) return;
    if (!places.length) {
      placeResults.innerHTML = '<p class="place-hint">未找到该地点，请换个关键词试试</p>';
      return;
    }
    placeResults.innerHTML = "";
    places.forEach(function (place) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "place-item";
      const name = document.createElement("span");
      name.className = "place-name";
      name.textContent = place.name;
      const meta = document.createElement("span");
      meta.className = "place-meta";
      meta.textContent = place.label;
      row.appendChild(name);
      row.appendChild(meta);
      row.addEventListener("click", function () {
        adoptPlace(place, row, meta);
      });
      placeResults.appendChild(row);
    });
  }

  async function searchPlaces() {
    if (!placeInput || !placeResults) return;
    const keyword = (placeInput.value || "").trim();
    if (keyword.length < 2) {
      placeResults.innerHTML = '<p class="place-hint">请至少输入 2 个汉字</p>';
      return;
    }
    placeResults.innerHTML = '<p class="place-hint">搜索中...</p>';
    try {
      const result = await api("/api/places/search/", { q: keyword });
      renderPlaces(result.places || []);
    } catch (error) {
      placeResults.innerHTML = '<p class="place-hint">搜索失败：' + error.message + '</p>';
    }
  }

  async function adoptPlace(place, row, meta) {
    row.disabled = true;
    row.classList.add("is-loading");
    meta.textContent = "正在采集最近 60 天数据，请稍候...";
    try {
      const result = await post("/api/places/adopt/", place);
      const name = result.city.name;
      if (select && !Array.from(select.options).some(function (option) { return option.value === name; })) {
        const option = document.createElement("option");
        option.value = name;
        option.textContent = name;
        select.appendChild(option);
      }
      if (!cities.includes(name)) cities.push(name);
      closePlace();
      toast(name + " 已接入，写入 " + (result.records || 0) + " 条记录", "success");
      if (select) select.value = name;
      current = name;
      localStorage.setItem(storageKey, name);
      window.dispatchEvent(new CustomEvent("city-change", { detail: name }));
    } catch (error) {
      row.disabled = false;
      row.classList.remove("is-loading");
      meta.textContent = "接入失败：" + error.message;
    }
  }

  if (placeBtn) placeBtn.addEventListener("click", openPlace);
  if (placeClose) placeClose.addEventListener("click", closePlace);
  if (placeSearchBtn) placeSearchBtn.addEventListener("click", searchPlaces);
  if (placeInput) {
    placeInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") searchPlaces();
    });
  }
  if (placeModal) {
    placeModal.addEventListener("click", function (event) {
      if (event.target === placeModal) closePlace();
    });
  }

  window.AirApp = {
    cities: cities,
    city: city,
    setCity: setCity,
    api: api,
    post: post,
    toast: toast,
    format: format,
  };
})();
