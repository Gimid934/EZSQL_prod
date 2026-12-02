"use strict";

const apiBase = document.querySelector('meta[name="api-base"]').content.replace(/\/+$/, "");

async function requestApi(path, method = "GET", body, signal) {
  const timeout = AbortSignal.timeout(15000);
  const requestSignal = signal ? AbortSignal.any([signal, timeout]) : timeout;
  let response;
  let data;
  try {
    response = await fetch(apiBase + path, {
      method,
      signal: requestSignal,
      ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
    data = await response.json().catch((error) => {
      if (requestSignal.aborted) throw error;
      return null;
    });
  } catch {
    if (signal?.aborted) throw signal.reason;
    if (timeout.aborted) {
      const mutation = (path === "/api/projects" && method === "POST") || method === "PUT" || method === "PATCH";
      throw new Error(mutation
        ? "Сервер не ответил вовремя. Изменение могло сохраниться. Проверьте проект на сервере перед повтором."
        : "Сервер не ответил вовремя. Повторите операцию.");
    }
    throw new Error("Сервер недоступен. Проверьте запуск API и повторите.");
  }
  if (!response.ok) {
    const error = new Error(data?.error?.message ?? `Ошибка API (${response.status}).`);
    error.code = data?.error?.code;
    error.status = response.status;
    throw error;
  }
  if (data === null) throw new Error("Сервер вернул ответ в неизвестном формате.");
  return data;
}

const projectPath = (id) => "/api/projects/" + encodeURIComponent(id);
const api = {
  projects: () => requestApi("/api/projects"),
  project: (id) => requestApi(projectPath(id)),
  create: (name) => requestApi("/api/projects", "POST", { name, template: "university" }),
  rename: (id, name, revision) => requestApi(projectPath(id), "PATCH", { name, revision }),
  save: (id, revision, tables, confirmDataLoss = false) => requestApi(projectPath(id) + "/schema", "PUT", {
    revision, schema: { tables }, ...(confirmDataLoss ? { confirmDataLoss: true } : {}),
  }),
  previewSchema: (tables, signal) => requestApi("/api/schema/sql", "POST", { schema: { tables } }, signal),
  query: (id, query) => requestApi(projectPath(id) + "/query/execute", "POST", query),
  lessons: () => requestApi("/api/lessons"),
  attempt: (id, query) => requestApi("/api/exercises/" + encodeURIComponent(id) + "/attempt", "POST", query),
  progress: () => requestApi("/api/progress"),
};
