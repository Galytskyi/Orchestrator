# Фаза «Разделение». Оркестратор отдельно от продукта

26.12.2026. Подробное описание фазы. Карточки её задач — в `tasks.md` рядом, раздел «Фаза разделения».
Задачи — `S.1`, `S.2` …, контрольная точка — `KS`. Ключ Jira всей фазы — EVC-106 (в коммитах папок
`plan` и `ev-charging-lab`: `EVC-106: Phase Orchestrator - Task 9: ...`).

## Зачем

Оркестратор — инструмент, а не часть продукта. На вход — план продукта (фазы и карточки), на выход — код
в git-репозитории продукта, `status.json` и итоги прогона. Сейчас он лежит внутри зарядной сети
(`ev-charging-lab`) и привязан к ней: путь `../plan` в 9 файлах, команды сборки и тестов в агенте `tester`,
слова продукта (`ctest`, `cmake`, OCPP, станции) в `run_report.py`, `developer`, `reviewer`, `run-tasks`.
Второй продукт (кафе) так не построить.

```text
┌──────────────┐  план: фазы, карточки   ┌──────────────┐
│ orchestrator │◄────────────────────────│ план продукта│
│ плагин:      │────────────────────────►│ status.json, │
│ skill, агенты│  статусы, итоги прогона │ results/     │
│ hooks, tools │                         └──────────────┘
└──────────────┘
   │  orchestrator.json: где план, проверки, заметки
   │  код: ветки задач и фаз
   ▼
┌──────────────┐
│ код продукта │
└──────────────┘
```

## Плагин или копия

Решено: **плагин** Claude Code. Проверено 26.12.2026 на Claude Code 2.1.356, опыт на диске E
(`claude -p "/probe" --plugin-dir <папка>`, плагин на одну сессию, без установки, `~/.claude` не тронут):

| Что | Итог |
|---|---|
| skill плагина | вызывается как `/probe` (без имени плагина) |
| агенты плагина | видны как `<плагин>:<агент>` — `probe:probe-agent`; так же приходят в `agent_type` hook'ов |
| hook'и плагина | `PreToolUse`, `PostToolUse` (Agent), `SubagentStop`, `Stop`, `SessionStart` срабатывают |
| `CLAUDE_PLUGIN_ROOT` | есть у hook'ов; в тексте skill и агента подставляется; виден и в Bash skill'а и агента |
| `CLAUDE_PROJECT_DIR` | папка продукта; `env` из `.claude/settings.json` продукта доходит до hook'ов |

Отсюда:

- агенты оркестратора зовутся `orchestrator:developer`, `orchestrator:tester`, `orchestrator:reviewer`,
  `orchestrator:card-checker`; hook и сводка узнают их и по старому имени без приставки;
- скрипты — `${CLAUDE_PLUGIN_ROOT}/tools/...`, не `tools/orchestrator/...` продукта;
- `run_tasks.py` запускает `claude -p "/run-tasks" --plugin-dir <orchestrator> --add-dir <план>`;
  человек в окне — `claude --plugin-dir ../orchestrator`;
- в Git Bash команда `claude -p "/run-tasks"` портит `/run-tasks` в путь Windows — нужен `MSYS_NO_PATHCONV=1`;
  `run_tasks.py` зовёт `claude` из Python, его это не касается.

## Файл → куда

| Что | Было | Стало |
|---|---|---|
| скрипты `status.py`, `check_phase.py`, `check_build.py`, `run_tasks.py`, `run_report.py` и тесты | `ev-charging-lab/tools/orchestrator/` | `orchestrator/tools/`, тесты `tools/tests/` |
| чтение настройки продукта | — | `orchestrator/tools/product.py` (новый) |
| skill `run-tasks` | `ev-charging-lab/.claude/skills/run-tasks/` | `orchestrator/skills/run-tasks/` |
| агенты `developer`, `tester`, `reviewer`, `card-checker` | `ev-charging-lab/.claude/agents/` | `orchestrator/agents/`, без слов продукта |
| hook `run_guard.py` и тесты | `ev-charging-lab/.claude/hooks/` | `orchestrator/hooks/`, тесты `hooks/tests/` |
| hook'и прогона в `settings.json` | `ev-charging-lab/.claude/settings.json` | `orchestrator/hooks/hooks.json` |
| манифест плагина | — | `orchestrator/.claude-plugin/plugin.json` |
| описание скриптов | `ev-charging-lab/tools/README.md` (часть) | `orchestrator/tools/README.md` |
| запуск прогона, переменные | `ev-charging-lab/AGENTS.md`, `.claude/README.md` (части) | `orchestrator/tools/README.md`; у продукта — ссылка |
| тест `check-commit-msg.sh` продукта | `ev-charging-lab/tools/orchestrator/tests/test_check_commit_msg.py` | `ev-charging-lab/tools/tests/` — остаётся у продукта |
| настройка продукта | — | `ev-charging-lab/orchestrator.json` (новый) |
| заметки продукта агентам: сборка, тесты, что без человека не проверить | агенты `tester`, `developer`, `reviewer`, `card-checker` | `ev-charging-lab/.claude/orchestrator/<агент>.md` (новые) |
| свой код, skills `build`, `run`, `spec`, `station-up`, `station-down`, агенты `ocpp-expert`, `frontend-reviewer`, `format-cpp.sh`, `tools/check.sh` | `ev-charging-lab` | там же |
| план оркестратора: `phase-orchestrator.md`, `full-run-readiness.md`, репетиции | `plan/docs/tasks/`, `plan/docs/results/rehearsals/` | `orchestrator/plan/`, `orchestrator/plan/results/rehearsals/` |
| разделы `plan.md` «Выполнение задач агентами» и «Переменные оркестратора» | `plan/docs/plan.md` | `orchestrator/plan/plan.md`; в `plan` — ссылка |
| раздел `plan.md` «Как работать быстро» | `plan/docs/plan.md` | остаётся: на него ссылается `plan/CLAUDE.md` (*по умолчанию*) |
| витрина: `README*.md`, `site/`, `assets/`, `tools/showcase/`, `docs/getting-started.md`, `docs/inside.md` | `plan` | `orchestrator`, те же пути |
| карточки фазы оркестратора O.1–O.8, `status.json`, `problems.md`, `docs/results/main/` | `plan/docs/tasks/`, `plan/docs/results/main/` | остаются у продукта: история прогона и данные `status.py` |

## Формат настройки продукта

Файл `orchestrator.json` в корне репозитория продукта, в git. Пути — от корня продукта; путь внутри плана —
от папки плана. Пустое или отсутствующее поле — значение по умолчанию.

| Поле | Что | По умолчанию |
|---|---|---|
| `product` | имя продукта, для текстов | имя папки |
| `plan` | папка плана: `docs/tasks/` (карточки, `phase-*.md`, `status.json`, `problems.md`) и итоги | — обязательно |
| `results` | папка итогов внутри плана; сводка прогона — `<results>/<run>/` | `docs/results` |
| `status_server` | репозиторий для `status.json` (голый git) | `origin` папки плана |
| `temp` | временная папка | `TASKS_TEMP_DIR`; переменная сильнее файла |
| `check_commands` | команды проверки, если у фазы нет блока «Команды проверки» в `phase-N.md` | — |
| `files_without_build` | файлы, изменение которых не требует сборки (шаблоны `fnmatch`) | `["*.md"]` |
| `build_commands` | регулярное выражение: какие команды агентов сводка считает сборкой и тестами | общее: `cmake`, `ctest`, `msbuild`, `make`, `pytest`, `unittest`, `npm test` … |
| `notes` | заметки продукта агентам: `{"developer": путь, "tester": …, "reviewer": …, "card-checker": …}` | нет заметок |

Переменные `TASKS_*` (`TASKS_TEST_EACH_TASK`, `TASKS_USE_JIRA` …) остаются в `.claude/settings.local.json` продукта:
они местные. Раскладка плана — прежняя: `docs/tasks/tasks.md`, `phase-N.md`, `status.json`, `problems.md`
(`TASKS_FOLDER`, `TASKS_FILE`, `STATUS_FILE`, `PROBLEMS_FILE` в `status.py`).

## Одна ветка и `status.json`

- **Одна ветка в обеих папках — остаётся.** Ветка прогона `<run>` — текущая ветка папки продукта; у
  репозитория статусов должна быть ветка того же имени (клон — `git clone -b <run>`). Папка плана — та,
  что названа в `plan`, а не `../plan`.
- **`status.json` на репозитории-сервере — остаётся.** Сервер — `status_server` или `origin` папки плана;
  клон — `<temp>/status/<run>`; итоги прогона коммитятся в клон и пушатся на сервер, план забирает их
  `git pull --ff-only`.

## Проверки

До переноса (на `main`, 26.12.2026) и после — одни и те же: тесты hook'ов и оркестратора, сборка и тесты
зарядной сети, `status.py phases` и `times` по `plan/docs/tasks/status.json`, `run_report.py` по ночному прогону
24.12.2026. Пробный прогон отделённого оркестратора — крошечный продукт `hello` на диске E.

## Потом

- Перенести `docs/tasks` в `ev-charging-lab` с английскими карточками (идея пользователя 26.12.2026);
  тогда `plan` в `orchestrator.json` укажет на сам продукт.
- Страница оркестратора (`ui/`): поля «план словами или файлом», «папка проекта», «папка плана продукта»;
  шаги «из слов — план» и «из плана — код» (решение 25.12.2026) — следующая фаза.
- Кафе — первый продукт, который отделённый оркестратор построит с нуля.
