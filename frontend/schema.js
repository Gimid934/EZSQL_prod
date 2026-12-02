"use strict";

const primaryKey = () => ({ id: "id", name: "id", type: "INTEGER", primaryKey: true });
const column = (name, type, references) => ({
  id: name, name, type, primaryKey: false, ...(references && { references }),
});
let tables = [
  {
    id: "students", name: "students",
    columns: [
      primaryKey(), column("name", "TEXT"), column("age", "INTEGER"),
      column("group_id", "INTEGER", { tableId: "groups", columnId: "id" }),
    ],
  },
  { id: "groups", name: "groups", columns: [primaryKey(), column("title", "TEXT")] },
];

const dialog = document.querySelector("#editor");
const form = document.querySelector("#table-form");
const target = document.querySelector("#target");
const error = document.querySelector("#error");
const status = document.querySelector("#status");
const fields = document.querySelector("#fields");
const addField = document.querySelector("#add-field");
const palette = document.querySelector("#palette");
const undoSchema = document.querySelector("#undo-schema");
const schemaHistory = new WeakMap();
const canvas = document.querySelector("#canvas");
const extent = document.querySelector("#extent");
const cards = document.querySelector("#tables");
const connectionPaths = document.querySelector("#connection-paths");
const tableCards = new Map();
const svgNamespace = "http://www.w3.org/2000/svg";
const zoomReset = document.querySelector("#zoom-reset");
const tablePicker = document.querySelector("#table-picker");
const nameInput = form.elements.namedItem("name");
const targetLabel = target.closest("label");
const positions = new Map([["students", { x: 28, y: 32 }], ["groups", { x: 310, y: 108 }]]);
const dataTypes = ["TEXT", "INTEGER", "REAL"];
let scale = 1;
let draggedTool;
let activeTool;
let editingLink;
let dropPosition;
let returnFocus;
let gesture;

function showPage() {
  const route = location.hash.slice(1);
  const taskOpen = route === "task-university" || route.startsWith("task/");
  const referenceTopic = route.startsWith("reference/");
  const page = taskOpen || route === "workspace" ? "workspace"
    : route === "tasks" ? "tasks"
    : route === "reference" || referenceTopic ? "reference" : "home";
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== page;
  for (const link of document.querySelectorAll("[data-page]")) {
    if (link.dataset.page === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.querySelector("#workspace-title").textContent = taskOpen ? "Студенты и группы" : "Университет";
  document.querySelector("#workspace-description").textContent = taskOpen
    ? "Найдите внешний ключ в students и определите, с каким полем groups он связан."
    : "Добавьте таблицу или изучите связи готовой схемы.";
  document.querySelector("#back-to-tasks").hidden = !taskOpen;
  if (page === "workspace") drawConnections();
  if (referenceTopic) document.getElementById(route)?.focus();
}

window.addEventListener("hashchange", showPage);

function element(tag, value, className = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = className;
  return node;
}

function removeButton(label, remove) {
  const button = element("button", "×", "schema-remove");
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.addEventListener("click", remove);
  return button;
}

function render() {
  const relations = document.querySelector("#relations");
  for (const card of tableCards.values()) card.remove();
  tableCards.clear();
  relations.replaceChildren();
  for (const table of tables) {
    const card = element("article", "", "table-card");
    card.dataset.tableId = table.id;
    tableCards.set(table.id, card);
    placeCard(card, positions.get(table.id));
    const list = element("ul", "");
    const heading = element("h3", table.name);
    heading.tabIndex = 0;
    heading.setAttribute("aria-label", `${table.name}, перемещение клавишами со стрелками`);
    heading.addEventListener("keydown", (event) => {
      const step = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }[event.key];
      if (!Array.isArray(step)) return;
      event.preventDefault();
      const { x, y } = positions.get(table.id);
      moveCard(card, x + step[0], y + step[1]);
      heading.scrollIntoView({ block: "nearest", inline: "nearest" });
    });
    const header = element("div", "", "schema-card-heading");
    header.append(heading, removeButton(`Удалить таблицу ${table.name}`, () => removeTable(table)));
    card.append(header, list);
    for (const field of table.columns) {
      const row = element("li", "");
      row.append(element("code", field.name));
      if (field.primaryKey) row.append(element("span", "PK", "key"));
      if (field.references) {
        row.append(element("span", "FK", "key"));
        const editLink = element("button", "↗", "schema-edit-link");
        editLink.type = "button";
        const label = `Изменить связь ${table.name}.${field.name}`;
        editLink.title = label;
        editLink.setAttribute("aria-label", label);
        editLink.addEventListener("click", () => openTool("edit-relation", table.id, null, editLink, field));
        row.append(editLink);
        relations.append(element("li", `${table.name}.${field.name} → ${field.references.tableId}.${field.references.columnId}`));
      }
      row.append(element("span", field.type, "type"));
      if (!field.primaryKey) {
        row.append(removeButton(`Удалить поле ${table.name}.${field.name}`, () => removeField(table, field)));
      }
      list.append(row);
    }
    cards.append(card);
  }
  drawConnections();
}

for (const button of document.querySelectorAll("[data-copy-sql]")) {
  const sqlPreview = document.getElementById(button.dataset.copySql);
  const copyStatus = document.getElementById(sqlPreview.id + "-status");
  button.addEventListener("click", async () => {
    if (!sqlPreview.value) return;
    try {
      await navigator.clipboard.writeText(sqlPreview.value);
      copyStatus.textContent = "SQL скопирован.";
    } catch {
      sqlPreview.focus();
      sqlPreview.select();
      copyStatus.textContent = document.execCommand("copy") ? "SQL скопирован." : "Текст выделен. Нажмите Ctrl+C или ⌘C.";
    }
  });
}

function placeCard(card, position) {
  card.style.left = `${position.x}px`;
  card.style.top = `${position.y}px`;
}

function drawConnections() {
  connectionPaths.replaceChildren();
  for (const table of tables) {
    const source = tableCards.get(table.id);
    table.columns.forEach((column, index) => {
      if (!column.references) return;
      const { tableId, columnId } = column.references;
      const destination = tableCards.get(tableId);
      if (!destination) return;
      const destinationIndex = tables.find((item) => item.id === tableId).columns.findIndex((field) => field.id === columnId);
      if (destinationIndex < 0) return;
      const start = positions.get(table.id);
      const end = positions.get(tableId);
      const toRight = end.x + destination.offsetWidth / 2 >= start.x + source.offsetWidth / 2;
      const x1 = start.x + (toRight ? source.offsetWidth : 0);
      const x2 = end.x + (toRight ? 0 : destination.offsetWidth);
      const fromRow = source.querySelectorAll("li")[index];
      const toRow = destination.querySelectorAll("li")[destinationIndex];
      const y1 = start.y + fromRow.offsetTop + fromRow.offsetHeight / 2;
      const y2 = end.y + toRow.offsetTop + toRow.offsetHeight / 2;
      const bend = Math.max(28, Math.abs(x2 - x1) / 2) * (toRight ? 1 : -1);
      const path = document.createElementNS(svgNamespace, "path");
      path.setAttribute("d", `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`);
      path.setAttribute("marker-end", "url(#fk-arrow)");
      connectionPaths.append(path);
    });
  }
}

function moveCard(card, x, y) {
  const position = { x: Math.max(0, x), y: Math.max(0, y) };
  positions.set(card.dataset.tableId, position);
  placeCard(card, position);
  resizeExtent();
  drawConnections();
}

function openTool(tool, tableId, position, trigger, field) {
  activeTool = tool;
  editingLink = field;
  dropPosition = position;
  returnFocus = trigger;
  const creating = tool === "table" || tool === "courses";
  const linking = tool === "relation" || Boolean(editingLink);
  form.reset();
  fields.replaceChildren();
  error.textContent = "";
  document.querySelector("#editor-title").textContent = editingLink ? `Связь поля ${editingLink.name}`
    : creating ? "Новая таблица" : linking ? "Внешний ключ" : "Новое поле";
  nameInput.closest("label").hidden = !creating;
  nameInput.disabled = !creating;
  form.querySelector("small").hidden = !creating;
  form.querySelector("p").hidden = !creating;
  document.querySelector("#existing-table").hidden = creating || Boolean(editingLink);
  fields.closest("fieldset").hidden = linking;
  targetLabel.hidden = !creating && !linking;
  tablePicker.replaceChildren(...tables.map((table) => new Option(table.name, table.id)));
  if (tableId) tablePicker.value = tableId;
  updateTargets();
  if (editingLink) target.value = editingLink.references.tableId;
  if (tool === "courses") {
    nameInput.value = "courses";
    appendField("title", "TEXT");
    appendField("credits", "INTEGER");
  }
  if (dataTypes.includes(tool)) appendField("", tool);
  dialog.showModal();
}

function updateTargets() {
  const creating = activeTool === "table" || activeTool === "courses";
  target.replaceChildren(new Option(editingLink ? "Без связи (удалить связь)" : creating ? "Без связи" : "Выберите таблицу", ""));
  for (const table of tables) {
    if (creating || table.id !== tablePicker.value || table.id === editingLink?.references.tableId) {
      target.add(new Option(table.name, table.id));
    }
  }
  target.required = activeTool === "relation";
}

function appendField(name = "", type = "TEXT") {
  const row = document.querySelector("#field-template").content.firstElementChild.cloneNode(true);
  row.querySelector(".remove-field").addEventListener("click", () => {
    row.remove();
    addField.focus();
  });
  row.querySelector("input").value = name;
  row.querySelector("select").value = type;
  fields.append(row);
  return row.querySelector("input");
}

addField.addEventListener("click", () => appendField().focus());
tablePicker.addEventListener("change", updateTargets);

for (const tool of palette.querySelectorAll("[data-tool]")) {
  tool.addEventListener("click", () => openTool(tool.dataset.tool, null, null, tool));
  tool.addEventListener("dragstart", (event) => {
    draggedTool = tool;
    event.dataTransfer.setData("text/plain", tool.dataset.tool);
    event.dataTransfer.effectAllowed = "copy";
  });
  tool.addEventListener("dragend", () => { draggedTool = null; });
}

canvas.addEventListener("dragover", (event) => {
  if (!draggedTool || draggedTool.disabled) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "copy";
});
canvas.addEventListener("drop", (event) => {
  if (!draggedTool || draggedTool.disabled) return;
  event.preventDefault();
  const bounds = canvas.getBoundingClientRect();
  const position = {
    x: Math.max(0, (event.clientX - bounds.left + canvas.scrollLeft) / scale),
    y: Math.max(0, (event.clientY - bounds.top + canvas.scrollTop) / scale),
  };
  openTool(draggedTool.dataset.tool, event.target.closest("[data-table-id]")?.dataset.tableId, position, draggedTool);
});

function zoom(next, x = canvas.clientWidth / 2, y = canvas.clientHeight / 2) {
  const worldX = (canvas.scrollLeft + x) / scale;
  const worldY = (canvas.scrollTop + y) / scale;
  scale = Math.max(0.5, Math.min(2, next));
  cards.style.transform = `scale(${scale})`;
  resizeExtent();
  canvas.scrollLeft = worldX * scale - x;
  canvas.scrollTop = worldY * scale - y;
  zoomReset.textContent = `${Math.round(scale * 100)}%`;
}

function resizeExtent() {
  const width = Math.max(1400, ...Array.from(tableCards.values(), (card) => card.offsetLeft + card.offsetWidth + 32));
  const height = Math.max(900, ...Array.from(tableCards.values(), (card) => card.offsetTop + card.offsetHeight + 32));
  cards.style.width = `${width}px`;
  cards.style.height = `${height}px`;
  extent.style.width = `${width * scale}px`;
  extent.style.height = `${height * scale}px`;
}

canvas.addEventListener("pointerdown", (event) => {
  if (event.button !== 0 || !event.isPrimary || gesture || !extent.contains(event.target)) return;
  const card = event.target.closest("[data-table-id]");
  if (card && !event.target.closest("h3")) return;
  const origin = card ? positions.get(card.dataset.tableId) : { x: canvas.scrollLeft, y: canvas.scrollTop };
  gesture = { card, origin, x: event.clientX, y: event.clientY, pointerId: event.pointerId };
  canvas.setPointerCapture(event.pointerId);
  canvas.classList.add("is-moving");
  card?.classList.add("is-moving");
});

canvas.addEventListener("pointermove", (event) => {
  if (gesture?.pointerId !== event.pointerId) return;
  const dx = event.clientX - gesture.x;
  const dy = event.clientY - gesture.y;
  if (gesture.card) {
    moveCard(gesture.card, gesture.origin.x + dx / scale, gesture.origin.y + dy / scale);
  } else {
    canvas.scrollLeft = gesture.origin.x - dx;
    canvas.scrollTop = gesture.origin.y - dy;
  }
});

function stopGesture(event) {
  if (gesture?.pointerId !== event.pointerId) return;
  gesture.card?.classList.remove("is-moving");
  canvas.classList.remove("is-moving");
  gesture = null;
}

canvas.addEventListener("pointerup", stopGesture);
canvas.addEventListener("pointercancel", stopGesture);
canvas.addEventListener("lostpointercapture", stopGesture);

canvas.addEventListener("wheel", (event) => {
  if (event.ctrlKey || !event.deltaY) return;
  event.preventDefault();
  const bounds = canvas.getBoundingClientRect();
  zoom(scale * (event.deltaY < 0 ? 1.12 : 1 / 1.12), event.clientX - bounds.left, event.clientY - bounds.top);
});
document.querySelector("#zoom-out").addEventListener("click", () => zoom(scale / 1.2));
document.querySelector("#zoom-in").addEventListener("click", () => zoom(scale * 1.2));
zoomReset.addEventListener("click", () => zoom(1));

document.querySelector("#cancel").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => returnFocus?.focus());

function schemaChanged(message) {
  render();
  zoom(scale);
  status.textContent = message;
  document.dispatchEvent(new Event("schema-change"));
}

function rememberSchemaEdit(undo) {
  const history = schemaHistory.get(tables) ?? [];
  history.push(undo);
  schemaHistory.set(tables, history);
}

function removeField(table, field) {
  const previous = table.columns;
  rememberSchemaEdit(() => { table.columns = previous; });
  table.columns = previous.filter((column) => column !== field);
  schemaChanged(`Поле ${table.name}.${field.name} удалено из черновика.`);
  tableCards.get(table.id).querySelector("h3").focus({ preventScroll: true });
}

function updateLink(table, field) {
  const related = tables.find((item) => item.id === target.value);
  const key = related?.columns.find((item) => item.primaryKey);
  if (target.value && !key) {
    error.textContent = "У выбранной таблицы нет первичного ключа.";
    target.focus();
    return;
  }
  dialog.close();
  if (related?.id === field.references.tableId && key?.id === field.references.columnId) return;
  const previous = table.columns;
  const { references, ...plainField } = field;
  const updated = key ? { ...plainField, type: key.type, references: { tableId: related.id, columnId: key.id } } : plainField;
  rememberSchemaEdit(() => { table.columns = previous; });
  table.columns = previous.map((item) => item === field ? updated : item);
  schemaChanged(key ? `Связь поля ${field.name} изменена.` : `Связь поля ${field.name} снята. Поле сохранено.`);
  tableCards.get(table.id).querySelector("h3").focus({ preventScroll: true });
}

function removeTable(table) {
  const editedTables = tables;
  const index = editedTables.indexOf(table);
  const affected = new Map();
  for (const other of editedTables) {
    if (other === table || !other.columns.some((field) => field.references?.tableId === table.id)) continue;
    affected.set(other, other.columns);
    other.columns = other.columns.map((field) => {
      if (field.references?.tableId !== table.id) return field;
      const { references, ...column } = field;
      return column;
    });
  }
  editedTables.splice(index, 1);
  rememberSchemaEdit(() => {
    editedTables.splice(index, 0, table);
    for (const [other, columns] of affected) other.columns = columns;
  });
  const details = affected.size ? " Ссылки на неё сняты, связанные поля остались." : "";
  schemaChanged(`Таблица ${table.name} удалена из черновика.${details}`);
  undoSchema.focus();
}

undoSchema.addEventListener("click", () => {
  const undo = schemaHistory.get(tables)?.pop();
  if (!undo) return;
  undo();
  schemaChanged("Последняя правка схемы отменена.");
  if (undoSchema.disabled) canvas.focus({ preventScroll: true });
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const existing = nameInput.disabled ? tables.find((table) => table.id === tablePicker.value) : null;
  if (editingLink) {
    updateLink(existing, editingLink);
    return;
  }
  const name = existing?.name ?? nameInput.value;
  const normalizedName = name.toLowerCase();
  if (!existing && (normalizedName === "__ezsql_project" || normalizedName.startsWith("sqlite_"))) {
    error.textContent = "Это имя таблицы зарезервировано. Выберите другое.";
    nameInput.focus();
    return;
  }
  if (!existing && tables.some((table) => table.name.toLowerCase() === normalizedName)) {
    error.textContent = "Таблица с таким именем уже есть.";
    form.elements.namedItem("name").focus();
    return;
  }

  const columns = existing ? [...existing.columns] : [primaryKey()];
  if (!targetLabel.hidden && target.value) {
    const related = tables.find((table) => table.id === target.value);
    const key = related?.columns.find((field) => field.primaryKey);
    if (!key) {
      error.textContent = "У выбранной таблицы нет первичного ключа.";
      target.focus();
      return;
    }
    const fieldName = `${related.name}_${key.name}`;
    if (columns.some((field) => field.name.toLowerCase() === fieldName.toLowerCase())) {
      error.textContent = `Поле ${fieldName} уже есть в таблице.`;
      target.focus();
      return;
    }
    columns.push(column(fieldName, key.type, { tableId: related.id, columnId: key.id }));
  }
  for (const row of fields.children) {
    const input = row.querySelector("input");
    const fieldName = input.value;
    if (columns.some((field) => field.name.toLowerCase() === fieldName.toLowerCase())) {
      error.textContent = `Поле ${fieldName} уже есть в таблице.`;
      input.focus();
      return;
    }
    columns.push(column(fieldName, row.querySelector("select").value));
  }
  if (existing) {
    const previous = existing.columns;
    rememberSchemaEdit(() => { existing.columns = previous; });
    existing.columns = columns;
  } else {
    const previousPosition = positions.get(name);
    const rect = canvas.getBoundingClientRect();
    positions.set(name, dropPosition ?? {
      x: (canvas.scrollLeft + Math.max(12, (rect.width - 236 * scale) / 2)) / scale,
      y: (canvas.scrollTop + 40 + ((tables.length - 2) % 4) * 28) / scale,
    });
    tables.push({ id: name, name, columns });
    const editedTables = tables;
    rememberSchemaEdit(() => {
      editedTables.pop();
      if (previousPosition) positions.set(name, previousPosition);
      else positions.delete(name);
    });
  }
  dialog.close();
  schemaChanged(existing ? `Таблица ${name} обновлена.` : `Таблица ${name} добавлена.`);
});

render();
showPage();
