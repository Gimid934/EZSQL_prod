# QA: TASK-002 — API проектов и сохранение схемы

Дата: 2026-12-01. Ветка: `feat/backend-schema`. Проверяемый коммит: `66c6031`.
Основание: сообщение `2026-12-01-020000-backend-project-schema.md`, требования R1, R2 и часть R5 о схеме; контракт `docs/api-contract.json`.
Прочитаны сообщения QA в локальной ветке и origin/feat/frontend-schema. `git fetch origin` и `git pull --ff-only` выполнены успешно, ветка актуальна. Код приложения не изменён.

## Результаты

| Проверка и шаги | Ожидается | Получено | Статус |
|---|---|---|---|
| `python backend/tests/check_sqlite.py` | Валидный шаблон, создание DDL, вставка вымышленных строк, неверный FK отклонён | `PASS: template validation, SQLite DDL, parameterized insert, FK enforcement` | PASS |
| Сбор интеграционных тестов: `python -m pytest backend/tests/test_projects.py -q` | Тесты запускаются | Сбор прерван: `ModuleNotFoundError: No module named 'fastapi'`, 1 error | NOT RUN |
| Запуск по README: `backend/.venv/Scripts/python -m pytest backend/tests -q` | Тесты запускаются | `No module named pytest` | NOT RUN |
| GET списка, POST пустого проекта/шаблона, GET проекта | 200/201 и корректная схема PK/FK | HTTP-запросы не выполнены из-за зависимостей | NOT RUN |
| PUT валидной схемы, новая revision, данные сохранены | 200, revision увеличена, строки доступны | HTTP-запросы не выполнены | NOT RUN |
| Устаревшая revision, неверный FK, опасное удаление поля | 409/422, прежняя схема и данные сохранены | HTTP-запросы не выполнены | NOT RUN |
| Некорректный ввод, отсутствующий проект | 422/404 и объект error по контракту | HTTP-запросы не выполнены | NOT RUN |
| Остановка сервера, запуск с прежним EZSQL_DATA_DIR, GET проекта | Та же сохранённая схема и revision | Сервер не запущен | NOT RUN |
| `git diff --check` до отчёта | Нет ошибок пробелов | Код возврата 0 | PASS |

SQLite-проверка исполняет извлечённые из приложения функции в памяти. Она не проверяет HTTP, файловое сохранение, миграцию и перезапуск. Ошибок приложения в выполненной проверке не обнаружено; приёмка API не завершена.

## Блокер и повторная проверка

Установка `backend/.venv/Scripts/python -m pip install -r backend/requirements.txt` завершилась ошибкой проверки сертификата PyPI (`CERTIFICATE_VERIFY_FAILED`). Повтор с системным pip 26.3 и явным `https://pypi.org/simple` также не установил зависимости: `No matching distribution found for fastapi==0.123.0 (from versions: none)`. Это не доказывает отсутствие версии в публичном реестре. Проверка сертификатов не отключалась.

Следующий шаг QA/backend: восстановить доступ к индексу с доверенными сертификатами, установить зависимости из `backend/requirements.txt`, выполнить `backend/.venv/Scripts/python -m pytest backend/tests -q`. Затем запустить uvicorn по README с отдельным временным EZSQL_DATA_DIR, создать university через POST, сохранить добавленное поле через PUT с revision=1, записать ответ revision=2, остановить процесс и запустить заново с тем же каталогом. GET должен вернуть сохранённый ответ. Повторить отрицательные случаи таблицы выше и убедиться, что GET и строки SQLite не изменились после ошибок. Использовать только вымышленные данные. SELECT, задания, прогресс и UI вне этой проверки.

## Повторная проверка через прокси — 2026-12-01

Предыдущий блокер снят. Установка завершилась успешно:
`python -m pip --python backend/.venv/Scripts/python.exe install --proxy http://127.0.0.1:3067 -r backend/requirements.txt --retries 0 --timeout 15 --disable-pip-version-check`.
Проверка сертификатов сохранена. Установлены FastAPI 0.123.0, Uvicorn 0.38.0, httpx 0.28.1, pytest 9.0.1.

| Проверка | Ожидается | Получено | Статус |
|---|---|---|---|
| `backend/.venv/Scripts/python -m pytest backend/tests -q` | Успешные интеграционные тесты | 2 passed, 1 warning, 0.89s | PASS |
| Пустой список, создание university, список проектов | 200/201, PK/FK и проект в списке | Подтверждено test_projects_persistence_and_schema | PASS |
| Добавление email, сохранение, повторное создание приложения с тем же каталогом | revision=2, сохранённый ответ и прежние строки с email=NULL | Подтверждено test_projects_persistence_and_schema | PASS |
| Устаревшая revision, неверный FK, удаление заполненного поля | 409 REVISION_CONFLICT, 422 INVALID_SCHEMA, 409 UNSAFE_SCHEMA_CHANGE; сохранённое состояние не меняется | Подтверждено test_projects_persistence_and_schema | PASS |
| Пустой проект и добавление таблицы с PK | Пустая схема, успешный PUT | Подтверждено test_empty_and_errors | PASS |
| Пропущенное имя, числовое имя, неизвестный шаблон | 422 INVALID_INPUT | Подтверждено test_empty_and_errors | PASS |
| Неизвестный проект GET/PUT | 404 | Подтверждено test_empty_and_errors | PASS |
| Повтор таблицы, недопустимое имя, BLOB, отсутствие PK | 422 | Подтверждено test_empty_and_errors | PASS |
| `backend/.venv/Scripts/python backend/tests/check_restart.py` | Реальный HTTP POST/PUT; остановка процесса; новый процесс с тем же EZSQL_DATA_DIR; GET и строки SQLite совпадают | PASS: HTTP create/save, process restart, persisted schema/revision/list and SQLite rows; exit 0 | PASS |
| `python backend/tests/check_sqlite.py` | DDL, вставка, отклонение неверного FK | PASS | PASS |

Добавлен воспроизводимый check_restart.py: отдельный временный каталог, сервер на localhost, вымышленные данные, оба процесса завершаются. При первом запуске все assertions прошли, но очистка временного каталога упала из-за незакрытого SQLite-соединения в самом QA-скрипте. Добавлено явное закрытие соединения; повтор завершился с кодом 0. Код приложения не менялся.

Осталось предупреждение DeprecationWarning в Starlette о anyio.abc.BlockingPortal; тесты не блокирует. В пределах API проектов и сохранения схемы ошибок не обнаружено. R1 проверен на уровне данных API, R2 и часть R5 о схеме подтверждены; интерфейс, SELECT, задания и прогресс не проверялись.
