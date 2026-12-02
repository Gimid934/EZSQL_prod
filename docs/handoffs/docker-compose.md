# Docker Compose: локальная сборка и запуск

Ветка feat/docker-compose, база origin/two_side_testing 2fb94bd. Запрошен запуск через Compose без публикации образов в Docker Hub.

Добавлены compose.yaml, Dockerfile для backend и frontend, nginx reverse proxy, именованный volume ezsql-data, backend healthcheck и .dockerignore с разрешённым списком файлов. Runtime-зависимости вынесены в backend/requirements-runtime.txt; разработческие requirements подключают этот файл. API запускается через uvicorn на 0.0.0.0 внутри контейнера, пользователь UID 10001. Порты хоста ограничены 127.0.0.1. Frontend использует тот же origin через nginx /api/, исходная meta конфигурация для обычного запуска не менялась.

Инструкция: [docker-compose.md](../docker-compose.md). Команда: docker compose up --build -d, интерфейс http://127.0.0.1:8765/, API http://127.0.0.1:8000. WEB_PORT/API_PORT переопределяют опубликованные порты без изменения frontend. down сохраняет том, down --volumes его удаляет. Рабочий backend/data не попадает в сборку и не используется как контейнерный том.

Проверки на Docker Desktop Linux Engine: config PASS, build обоих образов PASS, up --wait PASS, nginx -t PASS, UID 10001 PASS. Настоящие HTTP через nginx: 16 lessons, создание проекта, PUT схемы revision=2, SELECT с двумя строками, верная попытка PASS. После удаления контейнеров командой down и повторного up восстановлены та же schema/revision/rows/progress. Edge headless загрузил 16 карточек через настоящий proxy, без route overrides. pytest исходной совместной сборки — 51 passed, git diff --check PASS.

Ни docker push, ни публикация в Docker Hub не выполнялись. Docker скачал публичные базовые Python/nginx образы и pip-зависимости; итоговые ezsql-backend/ezsql-frontend находятся только в локальном Engine. После проверки Compose оставлен запущенным. В отдельном Docker-томе есть тестовый проект Docker Compose check; локальные проекты пользователя не изменялись. Для остановки — docker compose down.

QA/analyst: использовать эту ветку для отдельной проверки Compose; новые продуктовые frontend/backend изменения включать в совместную сборку по принятому порядку. Main и релиз не менялись.
