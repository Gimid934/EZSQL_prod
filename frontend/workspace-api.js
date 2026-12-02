"use strict";

const byId = (id) => document.getElementById(id);
const projectList = byId("projects");
const projectStatus = byId("project-status");
const projectNameDialog = byId("project-name-dialog");
const projectName = byId("project-name");
const projectNameStatus = byId("project-name-status");
const dataLossDialog = byId("data-loss-dialog");
let renamingProject = false;
const queryForm = byId("query-form");
const queryStatus = byId("query-status");
const queryTable = byId("query-table");
const queryJoin = byId("query-join");
const filterField = byId("filter-field");
const sortField = byId("sort-field");
const queryFields = byId("query-fields");
const previewTables = tables;
let serverLessons = new Map();
let completedExercises = null;
let project;
let savedTables = [];
let dirty = false;
let previewDirty = false;
let projectBusy = false;
let projectsLoaded = false;
let lessonsBusy = false;
let lessonsLoaded = false;
let lessonsError = "";
const emptyLessonTables = [];
let queryBusy = false;
let visibleSchema;
let joins = [];
let availableFields = [];

const taskId = () => location.hash === "#task-university" ? "students-by-group"
  : location.hash.startsWith("#task/") ? location.hash.slice(6) : null;
const isTask = () => taskId() !== null;
const activeLesson = () => serverLessons.get(taskId());
const schemaPreviewStatus = byId("schema-preview-status");
const retrySchemaPreview = byId("retry-schema-preview");
let schemaPreviewTimer;
let schemaPreviewRequest;

function setSqlPreview(id, sql) {
  const field = byId(id);
  const value = typeof sql === "string" ? sql : "";
  if (field.value === value) return;
  field.value = value;
  byId(id + "-status").textContent = "";
}
const projectView = () => location.hash === "#workspace";

function refreshSchemaPreview() {
  clearTimeout(schemaPreviewTimer);
  schemaPreviewRequest?.abort();
  schemaPreviewRequest = undefined;
  schemaPreviewStatus.textContent = "";
  retrySchemaPreview.hidden = true;
  const savedSql = dirty ? undefined : project?.schemaSql;
  setSqlPreview("schema-sql", isTask() ? activeLesson()?.schemaSql : projectView() ? savedSql : "");
  if (!projectView() || typeof savedSql === "string") return;

  const request = new AbortController();
  schemaPreviewRequest = request;
  const snapshot = structuredClone(tables);
  schemaPreviewStatus.textContent = "Загружаем SQL схемы…";
  schemaPreviewTimer = setTimeout(async () => {
    try {
      const { sql } = await api.previewSchema(snapshot, request.signal);
      if (request.signal.aborted) return;
      if (typeof sql !== "string") throw new Error("Сервер не вернул SQL схемы.");
      setSqlPreview("schema-sql", sql);
      schemaPreviewStatus.textContent = sql ? "" : "В схеме пока нет таблиц.";
    } catch (error) {
      if (request.signal.aborted) return;
      schemaPreviewStatus.textContent = `Не удалось получить SQL схемы. ${error.message}`;
      retrySchemaPreview.hidden = false;
    }
  }, 150);
}

retrySchemaPreview.addEventListener("click", refreshSchemaPreview);
const rememberProject = (id) => {
  try { localStorage.setItem("ezsql.projectId", id); } catch { /* Storage can be unavailable. */ }
};

function rememberedProject() {
  try { return localStorage.getItem("ezsql.projectId"); } catch { return null; }
}

function warnUnsavedChanges(event) {
  event.preventDefault();
  event.returnValue = true;
}

function updateControls() {
  byId("open-project").disabled = projectBusy || !projectList.value;
  for (const id of ["projects", "create-project", "reload-projects"]) byId(id).disabled = projectBusy;
  byId("rename-project").disabled = projectBusy || !project;
  byId("submit-project-name").disabled = projectBusy;
  byId("save-project").disabled = projectBusy || !project || !dirty;
  byId("deletion-draft-banner").hidden = !projectView() || !project || !dirty
    || !describeDeletions(project.schema.tables).length;
  byId("submit-query").disabled = !tables.length || queryBusy || (isTask() ? !serverLessons.has(taskId()) : projectBusy || !project || dirty);
  for (const tool of palette.querySelectorAll("[data-tool]")) {
    const needsTable = tool.dataset.tool !== "table" && tool.dataset.tool !== "courses";
    tool.disabled = projectBusy || isTask() || (needsTable && !tables.length);
    tool.draggable = !tool.disabled;
  }
  for (const button of cards.querySelectorAll(".schema-remove, .schema-edit-link")) {
    button.hidden = isTask();
    button.disabled = projectBusy;
  }
  undoSchema.disabled = projectBusy || isTask() || !schemaHistory.get(tables)?.length;
  if (dirty || previewDirty) window.addEventListener("beforeunload", warnUnsavedChanges);
  else window.removeEventListener("beforeunload", warnUnsavedChanges);
}

function setProject(next) {
  project = next;
  savedTables = structuredClone(next.schema.tables);
  dirty = false;
  previewDirty = false;
  rememberProject(next.id);
  syncWorkspace();
  refreshSchemaPreview();
  projectStatus.textContent = `Проект «${next.name}» открыт. Версия схемы: ${next.revision}.`;
}

async function loadProjectList(selected) {
  const projects = await api.projects();
  projectList.replaceChildren(new Option("Выберите проект", ""), ...projects.map((item) => new Option(item.name, item.id)));
  if (projects.some((item) => item.id === selected)) projectList.value = selected;
  return projects;
}

async function projectAction(action, feedback = projectStatus) {
  if (projectBusy) return;
  projectBusy = true;
  feedback.textContent = "Обращение к серверу…";
  updateControls();
  try {
    await action();
  } catch (error) {
    feedback.textContent = error.code === "REVISION_CONFLICT"
      ? `${error.message} Черновик сохранён на экране. Откройте проект заново, чтобы загрузить серверную версию.`
      : error.message;
  } finally {
    projectBusy = false;
    updateControls();
  }
}

function loadProjects() {
  return projectAction(async () => {
    const saved = project?.id ?? rememberedProject();
    const projects = await loadProjectList(saved);
    if (!project && !previewDirty && projects.some((item) => item.id === saved)) setProject(await api.project(saved));
    else projectStatus.textContent = projects.length ? "Выберите проект или создайте новый." : "Создайте первый проект «Университет».";
    projectsLoaded = true;
  });
}

function mayReplaceDraft() {
  return !(project ? dirty : previewDirty) || window.confirm("В схеме есть несохранённые изменения. Заменить их серверной схемой?");
}

byId("reload-projects").addEventListener("click", loadProjects);
projectList.addEventListener("change", updateControls);
byId("open-project").addEventListener("click", () => {
  if (!mayReplaceDraft()) return;
  projectAction(async () => setProject(await api.project(projectList.value)));
});
function openProjectName(renaming) {
  renamingProject = renaming;
  byId("project-name-title").textContent = renaming ? "Переименовать проект" : "Создать проект из примера «Университет»";
  byId("submit-project-name").textContent = renaming ? "Переименовать" : "Создать";
  projectName.value = renaming ? project.name : "";
  projectNameStatus.textContent = "";
  projectNameDialog.showModal();
}

byId("create-project").addEventListener("click", () => {
  if (mayReplaceDraft()) openProjectName(false);
});
byId("rename-project").addEventListener("click", () => openProjectName(true));
byId("cancel-project-name").addEventListener("click", () => projectNameDialog.close());
byId("project-name-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const name = projectName.value.trim();
  if (!name) {
    projectNameStatus.textContent = "Введите название проекта.";
    projectName.focus();
    return;
  }
  projectAction(async () => {
    if (renamingProject) {
      const updated = await api.rename(project.id, name, project.revision);
      project = { ...updated, schema: project.schema };
      syncWorkspace();
      refreshSchemaPreview();
      projectStatus.textContent = dirty
        ? "Проект переименован. Правки схемы ещё не сохранены."
        : `Проект переименован. Версия: ${project.revision}.`;
    } else {
      setProject(await api.create(name));
    }
    const option = [...projectList.options].find((item) => item.value === project.id);
    if (option) option.text = project.name;
    else projectList.add(new Option(project.name, project.id));
    projectList.value = project.id;
    projectNameDialog.close();
  }, projectNameStatus);
});
function describeDeletions(draft) {
  const current = new Map(draft.map((table) => [table.id, table]));
  const removed = [];
  for (const table of savedTables) {
    const updated = current.get(table.id);
    if (!updated) {
      removed.push(`Таблица ${table.name}`);
      continue;
    }
    const ids = new Set(updated.columns.map((field) => field.id));
    for (const field of table.columns) {
      if (!ids.has(field.id) && !field.primaryKey) removed.push(`Поле ${table.name}.${field.name}`);
    }
  }
  return removed;
}

function confirmDeletions(removed) {
  byId("data-loss-items").replaceChildren(...removed.map((name) => element("li", name)));
  dataLossDialog.returnValue = "cancel";
  dataLossDialog.showModal();
  return new Promise((resolve) => {
    dataLossDialog.addEventListener("close", () => resolve(dataLossDialog.returnValue === "confirm"), { once: true });
  });
}

byId("save-project").addEventListener("click", () => projectAction(async () => {
  const { id, revision } = project;
  const draft = structuredClone(project.schema.tables);
  let saved;
  try {
    saved = await api.save(id, revision, draft);
  } catch (error) {
    if (error.status !== 409 || error.code !== "UNSAFE_SCHEMA_CHANGE" || !projectView()) throw error;
    const removed = describeDeletions(draft);
    if (!removed.length) throw error;
    const confirmed = await confirmDeletions(removed);
    if (!confirmed || !projectView() || project.id !== id || project.revision !== revision
      || JSON.stringify(project.schema.tables) !== JSON.stringify(draft)) {
      projectStatus.textContent = "Сохранение отменено. Черновик остался на экране.";
      return;
    }
    projectStatus.textContent = "Сохраняем схему…";
    saved = await api.save(id, revision, draft, true);
  }
  setProject(saved);
  projectStatus.textContent = `Схема сохранена. Версия: ${saved.revision}.`;
}));

document.addEventListener("schema-change", () => {
  setSqlPreview("query-sql");
  byId("query-result").hidden = true;
  queryStatus.textContent = "";
  const changed = Boolean(schemaHistory.get(tables)?.length);
  if (project) {
    dirty = changed;
    projectStatus.textContent = dirty
      ? "Есть несохранённые изменения. Сохраните схему перед выполнением SELECT."
      : "Изменения отменены. Показана сохранённая схема.";
  } else {
    previewDirty = changed;
    projectStatus.textContent = changed
      ? "Вы редактируете пример. Откройте или создайте серверный проект для сохранения."
      : "Изменения примера отменены.";
  }
  setupQuery();
  updateControls();
  refreshSchemaPreview();
});

function syncWorkspace() {
  const task = isTask();
  const lesson = activeLesson();
  if (task) setSqlPreview("schema-sql", lesson?.schemaSql);
  byId("project-controls").hidden = task;
  projectStatus.hidden = task;
  palette.hidden = task;
  status.hidden = task;
  const next = task ? lesson?.schema.tables ?? emptyLessonTables : project?.schema.tables ?? previewTables;
  if (visibleSchema !== next) {
    setSqlPreview("query-sql");
    byId("query-result").hidden = true;
    queryStatus.textContent = "";
    visibleSchema = next;
    tables = next;
    tables.forEach((table, index) => {
      if (!positions.has(table.id)) positions.set(table.id, { x: 28 + (index % 2) * 282, y: 32 + Math.floor(index / 2) * 240 });
    });
    render();
    setupQuery();
  }
  if (task) {
    byId("workspace-title").textContent = lesson?.title ?? "Задание";
    byId("workspace-description").textContent = lesson?.instructions ?? (lessonsBusy
      ? "Загружаем задание…" : lessonsError || "Задание не найдено.");
    byId("task-tools").textContent = lesson && completedExercises?.has(lesson.id) ? "Задание выполнено." : "";
  } else {
    byId("task-tools").textContent = "";
    if (project) byId("workspace-title").textContent = project.name;
  }
  byId("submit-query").textContent = task ? "Проверить решение" : "Выполнить SELECT";
  byId("query-limit").closest("label").hidden = task;
  updateControls();
}

const lessonLevels = new Map([
  ["easy", "Лёгкий уровень"],
  ["medium", "Средний уровень"],
  ["hard", "Сложный уровень"],
]);

function lessonCard(item) {
  const { id } = item;
  const card = element("article", "", "task-card");
  const state = completedExercises?.has(id) ? "Выполнено"
    : completedExercises ? "Не выполнено" : "Прогресс недоступен";
  const link = element("a", "Открыть задание", "button");
  link.href = "#task/" + id;
  link.setAttribute("aria-label", `Открыть задание «${item.title}»`);
  card.append(element("h3", item.title), element("p", item.instructions), element("p", state, "lesson-state"), link);
  return card;
}

function lessonGroup(id, title, lessons) {
  const group = element("section", "", "lesson-group");
  group.dataset.level = id;
  const heading = element("h2", title);
  heading.id = "lesson-level-" + id;
  group.setAttribute("aria-labelledby", heading.id);
  const list = element("div", "", "lesson-group-cards");
  list.append(...lessons.map(lessonCard));
  group.append(heading, list);
  return group;
}

function renderCatalog() {
  const byLevel = new Map([...lessonLevels.keys()].map((level) => [level, []]));
  const unclassified = [];
  let introduction;
  for (const lesson of serverLessons.values()) {
    if (lesson.id === "students-by-group" && !lesson.difficulty) introduction = lesson;
    else (byLevel.get(lesson.difficulty) ?? unclassified).push(lesson);
  }
  const sections = [];
  if (introduction) sections.push(lessonGroup("intro", "Вводное задание", [introduction]));
  for (const [level, title] of lessonLevels) {
    const lessons = byLevel.get(level);
    if (lessons.length) sections.push(lessonGroup(level, title, lessons));
  }
  if (unclassified.length) sections.push(lessonGroup("other", "Задания без уровня", unclassified));
  byId("lesson-catalog").replaceChildren(...sections);
}

async function loadLessons() {
  if (lessonsBusy) return;
  lessonsBusy = true;
  lessonsError = "";
  byId("reload-lessons").disabled = true;
  const message = byId("lessons-status");
  message.textContent = "Загружаем задание…";
  if (isTask()) syncWorkspace();
  try {
    const lessons = await api.lessons();
    serverLessons = new Map(lessons.map((item) => [item.id, item]));
    lessonsLoaded = true;
    message.textContent = lessons.length ? "" : "На сервере пока нет заданий.";
    try {
      completedExercises = lessons.length ? new Set((await api.progress()).completedExerciseIds) : null;
    } catch {
      completedExercises = null;
    }
  } catch (error) {
    lessonsError = error.message;
    message.textContent = lessonsError;
  } finally {
    lessonsBusy = false;
    byId("reload-lessons").disabled = false;
    renderCatalog();
    if (isTask()) syncWorkspace();
  }
}

byId("reload-lessons").addEventListener("click", loadLessons);

function setupQuery() {
  queryTable.replaceChildren(...tables.map((table) => new Option(table.name, table.id)));
  updateJoins();
}

function updateJoins() {
  const id = queryTable.value;
  joins = [];
  for (const table of tables) {
    for (const field of table.columns) {
      const right = field.references;
      if (!right || table.id === right.tableId || (table.id !== id && right.tableId !== id)) continue;
      const left = { tableId: table.id, columnId: field.id };
      const related = tables.find((item) => item.id === right.tableId);
      const key = related?.columns.find((item) => item.id === right.columnId);
      if (!key) continue;
      joins.push({ label: `${table.name}.${field.name} → ${related.name}.${key.name}`, tableId: table.id === id ? right.tableId : table.id, left, right });
    }
  }
  queryJoin.replaceChildren(new Option("Без JOIN", ""), ...joins.map((join, index) => new Option(join.label, index)));
  updateQueryFields();
}

function updateQueryFields() {
  const joined = joins[queryJoin.value]?.tableId;
  availableFields = [queryTable.value, joined].map((id) => tables.find((table) => table.id === id)).filter(Boolean)
    .flatMap((table) => table.columns.map((column) => ({
      field: { tableId: table.id, columnId: column.id },
      label: `${table.name}.${column.name}`,
      type: column.type,
    })));
  queryFields.replaceChildren(...availableFields.map((item, index) => {
    const label = element("label", "", "query-field");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = index;
    label.append(input, item.label);
    return label;
  }));
  for (const select of [filterField, sortField]) {
    select.replaceChildren(new Option("Без поля", ""), ...availableFields.map((item, index) => new Option(item.label, index)));
  }
}

queryTable.addEventListener("change", updateJoins);
queryJoin.addEventListener("change", updateQueryFields);

function readQuery() {
  const fields = [...queryFields.querySelectorAll(":checked")].map((input) => availableFields[input.value].field);
  if (!fields.length) throw new Error("Выберите хотя бы одно поле результата.");
  const query = { tableId: queryTable.value, fields };
  const join = joins[queryJoin.value];
  if (join) query.join = { tableId: join.tableId, left: join.left, right: join.right };
  const filter = availableFields[filterField.value];
  if (filter) {
    const raw = byId("filter-value").value;
    const value = filter.type === "TEXT" ? raw : Number(raw);
    if (filter.type !== "TEXT" && (!raw.trim() || !Number.isFinite(value))) throw new Error("Введите число для фильтра.");
    if (filter.type === "INTEGER" && (!/^[+-]?\d+$/.test(raw.trim()) || !Number.isSafeInteger(value))) {
      throw new Error("Введите целое число от −9007199254740991 до 9007199254740991.");
    }
    query.filter = { field: filter.field, op: byId("filter-op").value, value };
  }
  const sort = availableFields[sortField.value];
  if (sort) query.sort = { field: sort.field, direction: byId("sort-direction").value };
  if (!isTask()) query.limit = Number(byId("query-limit").value);
  return query;
}

function showResult(result) {
  setSqlPreview("query-sql", result.displaySql ?? result.sql);
  byId("result-explanation").textContent = result.explanation;
  const head = document.createElement("thead");
  head.insertRow().append(...result.columns.map((name) => {
    const cell = element("th", name);
    cell.scope = "col";
    return cell;
  }));
  const body = document.createElement("tbody");
  for (const row of result.rows) body.insertRow().append(...row.map((value) => element("td", value === null ? "NULL" : String(value))));
  byId("result-table").replaceChildren(head, body);
  byId("query-result").hidden = false;
  queryStatus.textContent = result.rows.length
    ? `Строк: ${result.rows.length}${result.truncated ? ". Результат ограничен." : "."}`
    : "Запрос выполнен. Подходящих строк нет.";
}

queryForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (byId("submit-query").disabled) return;
  const task = isTask();
  const exerciseId = taskId();
  const source = visibleSchema;
  const stillVisible = () => task === isTask() && source === visibleSchema && (task || !dirty);
  queryBusy = true;
  setSqlPreview("query-sql");
  updateControls();
  byId("query-result").hidden = true;
  queryStatus.textContent = "Выполняем запрос…";
  try {
    const query = readQuery();
    if (task) {
      const attempt = await api.attempt(exerciseId, query);
      if (stillVisible()) queryStatus.textContent = attempt.feedback;
      if (attempt.correct) {
        completedExercises ??= new Set();
        completedExercises.add(exerciseId);
        renderCatalog();
        if (stillVisible()) syncWorkspace();
      }
    } else {
      const result = await api.query(project.id, query);
      if (stillVisible()) showResult(result);
    }
  } catch (error) {
    if (stillVisible()) queryStatus.textContent = error.message;
  } finally {
    queryBusy = false;
    updateControls();
  }
});

function onRouteChange() {
  if (!projectView() && dataLossDialog.open) dataLossDialog.close("cancel");
  setSqlPreview("query-sql");
  queryStatus.textContent = "";
  byId("query-result").hidden = true;
  syncWorkspace();
  refreshSchemaPreview();
  if (projectView() && !projectsLoaded) loadProjects();
  if (location.hash === "#tasks" || (isTask() && !lessonsLoaded)) loadLessons();
}

window.addEventListener("hashchange", onRouteChange);
renderCatalog();
onRouteChange();
