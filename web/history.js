(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.OCRHistory = api;
}(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  function canManage(user) { return !!user && user.role === "admin"; }
  function integer(value, fallback, max) {
    var n = Number(value);
    return Number.isFinite(n) && n >= 1 ? Math.min(Math.floor(n), max) : fallback;
  }
  function buildQuery(values, user) {
    values = values || {};
    var query = {};
    ["q", "category", "from", "to"].forEach(function (key) {
      var value = String(values[key] || "").trim();
      if (value) query[key] = value;
    });
    if (["pending", "reviewed"].indexOf(values.review_status) !== -1) query.review_status = values.review_status;
    if (["done", "needs", "running"].indexOf(values.recognition) !== -1) query.recognition = values.recognition;
    if (canManage(user) && values.user_id) query.user_id = String(values.user_id);
    query.page = integer(values.page, 1, 1000000);
    query.page_size = integer(values.page_size, 20, 100);
    return query;
  }
  function element(tag, text, className) {
    var node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function field(form, name, label, options, type) {
    var wrap = element("label", undefined, "v2Field");
    wrap.appendChild(element("span", label));
    var input = element(options ? "select" : "input");
    input.name = name;
    if (!options) input.type = type || "text";
    else options.forEach(function (entry) {
      var option = element("option", entry[1]); option.value = entry[0]; input.appendChild(option);
    });
    wrap.appendChild(input); form.appendChild(wrap); return input;
  }
  function mount(host, options) {
    options = options || {};
    var api = options.api || globalThis.OCRApi;
    var user = options.user;
    var page = 1, pageSize = 20, total = 0, serial = 0, active = false;
    host.classList.add("v2View", "historyView");
    host.hidden = true;
    var heading = element("div", undefined, "v2ViewHeading");
    heading.appendChild(element("h2", "历史材料"));
    heading.appendChild(element("span", "查询服务器保存的材料，点击材料查看详情", "v2Muted"));
    host.appendChild(heading);
    var form = element("form", undefined, "v2Filters");
    form.setAttribute("aria-label", "历史查询条件");
    field(form, "q", "材料名称").setAttribute("data-testid", "history-name");
    field(form, "category", "材料类别", [["", "全部类别"],["未分类","未分类"],["业务凭证","业务凭证"],["身份证","身份证"],["财务报表","财务报表"],["合同","合同"],["其他","其他"]]);
    field(form, "review_status", "核对状态", [["","全部"],["pending","待核对"],["reviewed","已核对"]]);
    field(form, "recognition", "识别状态", [["","全部"],["done","识别完成"],["needs","需处理"],["running","识别中"]]);
    field(form, "from", "创建日期起", null, "date");
    field(form, "to", "创建日期止", null, "date");
    var users = canManage(user) ? field(form, "user_id", "经办人", [["", "全部经办人"]]) : null;
    var search = element("button", "查询", "btn primary"); search.type = "submit"; search.setAttribute("data-testid", "history-query"); form.appendChild(search);
    var reset = element("button", "重置", "btn"); reset.type = "button"; form.appendChild(reset);
    host.appendChild(form);
    var status = element("p", "", "v2Status"); status.setAttribute("role", "status"); host.appendChild(status);
    var scroll = element("div", undefined, "v2TableScroll");
    var table = element("table", undefined, "v2Table"); table.setAttribute("data-testid", "history-table");
    var thead = element("thead"), headrow = element("tr");
    ["材料名称", "类别", "页数", "状态", "经办人", "创建时间", "导出次数"].forEach(function (text) { headrow.appendChild(element("th", text)); });
    thead.appendChild(headrow); table.appendChild(thead);
    var tbody = element("tbody"); table.appendChild(tbody); scroll.appendChild(table); host.appendChild(scroll);
    var pager = element("div", undefined, "v2Pager");
    var previous = element("button", "上一页", "btn"), next = element("button", "下一页", "btn"), counter = element("span");
    pager.appendChild(previous); pager.appendChild(counter); pager.appendChild(next); host.appendChild(pager);
    function values() {
      var output = {}; Array.prototype.forEach.call(form.elements, function (input) { if (input.name) output[input.name] = input.value; });
      output.page = page; output.page_size = pageSize; return output;
    }
    function fail(error) { status.textContent = error.message || "历史查询失败，请重试"; if (options.onError) options.onError(error); }
    async function openDocument(id) {
      try { var response = await api.getDocument(id); if (options.onOpen) await options.onOpen(response.document); }
      catch (error) { fail(error); }
    }
    async function load() {
      var token = ++serial;
      status.textContent = "正在查询…";
      search.disabled = true;
      try {
        var response = await api.listDocuments(buildQuery(values(), user));
        if (token !== serial) return;
        total = Number(response.total || 0); tbody.textContent = "";
        (response.items || []).forEach(function (item) {
          var row = element("tr");
          var name = element("td"), link = element("button", item.name, "v2TextButton");
          link.type = "button"; link.setAttribute("data-testid", "history-open-" + item.id); link.addEventListener("click", function () { openDocument(item.id); }); name.appendChild(link); row.appendChild(name);
          var state = ({done:"识别完成", needs:"需处理", running:"识别中"})[item.recognition] || item.recognition || "—";
          state += " · " + (item.review_status === "reviewed" ? "已核对" : "待核对");
          [item.category, item.page_count, state, item.display_name || item.username || "—", item.created_at ? new Date(item.created_at).toLocaleString("zh-CN", {hour12:false}) : "—", item.export_count || 0].forEach(function (text) { row.appendChild(element("td", String(text == null ? "—" : text))); });
          tbody.appendChild(row);
        });
        status.textContent = total ? "共 " + total + " 份材料" : "没有符合条件的材料";
        counter.textContent = "第 " + page + " / " + Math.max(1, Math.ceil(total / pageSize)) + " 页";
        previous.disabled = page <= 1; next.disabled = page * pageSize >= total;
      } catch (error) { if (token === serial) fail(error); }
      finally { if (token === serial) search.disabled = false; }
    }
    async function loadUsers() {
      if (!users) return;
      try {
        var response = await api.listUsers();
        (response.items || response.users || []).forEach(function (item) { var option = element("option", (item.display_name || item.username) + "（" + item.username + "）"); option.value = item.id; users.appendChild(option); });
      } catch (error) { fail(error); }
    }
    form.addEventListener("submit", function (event) { event.preventDefault(); page = 1; load(); });
    reset.addEventListener("click", function () { form.reset(); page = 1; load(); });
    previous.addEventListener("click", function () { if (page > 1) { page--; load(); } });
    next.addEventListener("click", function () { if (page * pageSize < total) { page++; load(); } });
    return {
      show: function () { host.hidden = false; active = true; if (users && users.options.length === 1) loadUsers(); return load(); },
      hide: function () { host.hidden = true; active = false; serial++; },
      reload: function () { if (active) return load(); },
      destroy: function () { serial++; host.textContent = ""; }
    };
  }
  return {buildQuery:buildQuery, canManage:canManage, mount:mount};
}));
