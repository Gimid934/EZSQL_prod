# Запуск через Docker Compose

Нужны Docker Engine с Linux-контейнерами и Docker Compose. В Windows запустите Docker Desktop и дождитесь готовности движка. Python и Node на компьютере для этого способа не нужны.

Из корня репозитория:

```powershell
docker compose up --build -d
docker compose ps
```

Откройте **http://127.0.0.1:8765/**. API доступен на http://127.0.0.1:8000, Swagger — http://127.0.0.1:8000/docs. Порты опубликованы только на loopback.

Compose собирает образы локально из backend/Dockerfile и frontend/Dockerfile. Ничего не отправляется в Docker Hub. При первой сборке Docker скачивает публичные базовые образы Python и nginx, а pip — зависимости из PyPI. Для сборки нужен доступ к этим источникам. Настройки прокси Docker Desktop при необходимости задаются в самом Docker Desktop; адрес локального прокси Windows не встраивается в образ.

## Как соединены сервисы

nginx отдаёт интерфейс и проксирует `/api/` в backend:8000. При сборке frontend значение meta api-base становится пустым, и браузер обращается к API через тот же origin. Исходный frontend/index.html для запуска без Docker не меняется. CORS и внешний адрес API настраивать для Compose не нужно. Backend внутри контейнера слушает 0.0.0.0, стартует непривилегированным пользователем. Frontend запускается после успешной проверки `/api/lessons`.

SQLite-проекты и progress.db находятся в `/data` и хранятся в именованном томе `ezsql-data` текущего Compose-проекта. Обычная остановка сохраняет этот том:

```powershell
docker compose down
docker compose up -d
```

Удаление тома (`down --volumes`) удалит эти данные. Каталог локального запуска backend/data не копируется и не подключается автоматически: Docker использует отдельное хранилище.

## Порты и обновление

Если штатные порты заняты, в PowerShell перед запуском:

```powershell
$env:WEB_PORT = "8766"
$env:API_PORT = "8001"
docker compose up --build -d
```

Интерфейс откроется на http://127.0.0.1:8766/. Благодаря nginx менять meta api-base не требуется. Эти значения можно также записать в локальный `.env` как WEB_PORT=8766 и API_PORT=8001.

После изменения кода выполняйте `docker compose up --build -d`. Для перезапуска без пересборки — `docker compose restart`. Для диагностики:

```powershell
docker compose config --quiet
docker compose ps
docker compose logs --tail 100 backend frontend
```

Если Docker сообщает об отсутствии dockerDesktopLinuxEngine/docker_engine, запустите Docker Desktop. При занятом порте задайте другой, сохранив одинаковые WEB_PORT/API_PORT при следующих командах. Ошибка скачивания зависимости относится к сети сборки, а не к CORS браузера.

В контекст сборки включены только нужные исходники и контракт. Остальные файлы исключены через .dockerignore. Backend устанавливает только runtime-зависимости; pytest/httpx остаются в requirements для разработки.

## Выполненные проверки

Ветка feat/docker-compose подготовлена от совместной сборки two_side_testing 2fb94bd.
Проверены `docker compose config --quiet`, реальная локальная сборка обоих образов,
`up --wait`, `nginx -t`, пользователь backend UID 10001, 16 заданий, создание и
сохранение проекта, SELECT и верная попытка через nginx. После `down` и `up`
подтверждены прежняя схема, revision, строки и прогресс из volume. Edge headless
загрузил все 16 карточек по настоящему API без перенаправления запросов. Серверные
тесты исходной совместной сборки — 51 passed. Образы в реестр не отправлялись.
