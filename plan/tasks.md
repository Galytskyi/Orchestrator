# Оркестратор — задачи

Карточки по образцу `plan/docs/tasks/tasks.md` зарядной сети. «Файлы» — пути от корня репозитория,
где файл лежит: `orchestrator/…`, `ev-charging-lab/…`, `plan/…`.

## Фаза разделения

Описание — `phase-split.md`. Ключ Jira всей фазы — EVC-106: Split the orchestrator from the product.

| № | Задача | Зависит от |
|---|---|---|
| S.1 | Перенос частей оркестратора как есть | — |
| S.2 | Плагин: манифест, hook'и, имена агентов, путь к скриптам | S.1 |
| S.3 | Настройка продукта `orchestrator.json` в скриптах | S.1 |
| S.4 | Агенты и skill без слов продукта; заметки продукта | S.2, S.3 |
| S.5 | Зарядная сеть на отделённом оркестраторе | S.4 |
| S.6 | План оркестратора и витрина — из `plan` в `orchestrator` | S.1 |
| KS | Контрольная точка: проверки и пробный прогон | S.1–S.6 |

### Задача S.1. Перенос частей оркестратора как есть: код и тесты живут в своём репозитории

*Фаза разделения · Jira EVC-106 · зависит от: — · следующая: S.2, S.3, S.6*

**Зачем.** Перенос отдельно от изменения: ревьюер видит, что файлы пришли без правок.

**Что сделать.** Скопировать из `main` папки `ev-charging-lab` без изменений: `tools/orchestrator/*.py` →
`tools/`, `tools/orchestrator/tests/` → `tools/tests/` (кроме `test_check_commit_msg.py` — он проверяет скрипт
продукта), `.claude/skills/run-tasks/` → `skills/run-tasks/`, четыре агента → `agents/`,
`.claude/hooks/run_guard.py` и `tests/` → `hooks/`.

**Файлы.** `orchestrator/tools/`, `orchestrator/skills/run-tasks/SKILL.md`, `orchestrator/agents/`, `orchestrator/hooks/`.

**Готово, когда:** файлы побайтно равны своим в `main` (`git diff --no-index`).

**Ожидаемое время:** 10 мин.

### Задача S.2. Плагин: оркестратор приходит в сессию продукта одним ключом `--plugin-dir`

*Фаза разделения · Jira EVC-106 · зависит от: S.1 · следующая: S.4*

**Зачем.** Копия в `.claude/` каждого продукта расходится с оригиналом; плагин — один на все продукты и ещё
один AI-инструмент.

**Что сделать.**

1. `.claude-plugin/plugin.json` (имя `orchestrator`), `hooks/hooks.json` — те же hook'и, что были в
   `settings.json` продукта, через `${CLAUDE_PLUGIN_ROOT}/hooks/run_guard.py`.
2. `run_guard.py`: скрипт статусов — `tools/status.py` плагина; `tester` узнаётся и как `orchestrator:tester`;
   файлы прогона — вся папка плагина, `orchestrator.json` и `.claude/orchestrator/` продукта.
3. `run_tasks.py`: продукт — текущая папка; `claude -p "/run-tasks" --plugin-dir <плагин> --add-dir <план>`.
4. `run_report.py`: агенты `orchestrator:<имя>` считаются как `<имя>`.

**Файлы.** `orchestrator/.claude-plugin/plugin.json`, `orchestrator/hooks/hooks.json`, `orchestrator/hooks/run_guard.py`,
`orchestrator/hooks/tests/test_run_guard.py`, `orchestrator/tools/run_tasks.py`, `orchestrator/tools/run_report.py`,
их тесты.

**Готово, когда:** тесты `hooks/tests` и `tools/tests` проходят; у hook'а и сводки есть тест на имя с приставкой.

**Ожидаемое время:** 40 мин.

### Задача S.3. Настройка продукта `orchestrator.json`: пути и команды продукта — не текстом в коде

*Фаза разделения · Jira EVC-106 · зависит от: S.1 · следующая: S.4*

**Зачем.** `../plan`, папка продукта рядом с `tools/orchestrator`, `frontend/*` и шаблон сборки в сводке
зашиты в скриптах.

**Что сделать.** `tools/product.py` — чтение `orchestrator.json` (формат — `phase-split.md`). Им пользуются:
`status.py` и `check_phase.py` (план по умолчанию, папка относительных логов), `check_build.py` (план,
`check_commands`, `files_without_build`), `run_tasks.py` (план, сервер статусов, `temp`), `run_report.py`
(папка продукта, `results`, `build_commands`). Тесты на каждое поле.

**Файлы.** `orchestrator/tools/product.py`, `orchestrator/tools/{status,check_phase,check_build,run_tasks,run_report}.py`,
`orchestrator/tools/tests/test_product.py` и тесты этих скриптов, `orchestrator/tools/README.md`.

**Готово, когда:** скрипты без настройки ведут себя как раньше там, где путь дан явно (`--repo`, `--plan`);
без `--repo` берут план из `orchestrator.json`.

**Ожидаемое время:** 60 мин.

### Задача S.4. Агенты и skill без слов продукта: сборка, тесты и ограничения — в заметках продукта

*Фаза разделения · Jira EVC-106 · зависит от: S.2, S.3 · следующая: S.5*

**Зачем.** `tester` знает `ctest` и VS2019, `developer` — clang-format, `reviewer` — C++ и Podman,
`run-tasks` и `card-checker` — `../plan` и Linux-машину. Для другого продукта это неверно.

**Что сделать.** Убрать слова продукта из `agents/*.md` и `skills/run-tasks/SKILL.md`: агент читает
`orchestrator.json` своей рабочей папки и заметку `notes.<агент>`; skill берёт пути из настройки, скрипты —
из `${CLAUDE_PLUGIN_ROOT}/tools`, агентов — `orchestrator:<имя>`. Снятое — в заметки зарядной сети (S.5).

**Файлы.** `orchestrator/agents/*.md`, `orchestrator/skills/run-tasks/SKILL.md`.

**Готово, когда:** `grep -i "ctest\|cmake\|ocpp\|station\|vs2019\|\.\./plan"` по агентам и skill пуст.

**Ожидаемое время:** 45 мин.

### Задача S.5. Зарядная сеть на отделённом оркестраторе: у продукта — его код и его настройка

*Фаза разделения · Jira EVC-106 · зависит от: S.4 · следующая: KS*

**Зачем.** Копии оркестратора в продукте расходятся с оригиналом; удаляются только после того, как он
заработал из нового места.

**Что сделать.** В `ev-charging-lab`: `orchestrator.json` и `.claude/orchestrator/*.md` (снятое с агентов);
`test_check_commit_msg.py` → `tools/tests/` (перенос, затем путь); удалить `tools/orchestrator/`, skill
`run-tasks`, четыре агента, `run_guard.py` и его тесты; из `settings.json` — hook'и прогона и `../plan`;
`AGENTS.md`, `tools/README.md`, `.claude/README.md` — ссылка на оркестратор и `orchestrator.json`.

**Файлы.** `ev-charging-lab/orchestrator.json`, `ev-charging-lab/.claude/orchestrator/`, `ev-charging-lab/.claude/settings.json`,
`ev-charging-lab/tools/tests/test_check_commit_msg.py`, `ev-charging-lab/AGENTS.md`, `ev-charging-lab/tools/README.md`,
`ev-charging-lab/.claude/README.md`.

**Готово, когда:** сборка и тесты зарядной сети — как до переноса; `status.py phases`, `times`, `run_report.py`
из `orchestrator` по её данным — те же; `grep "\.\./plan"` вне `docs/` и `orchestrator.json` пуст.

**Ожидаемое время:** 45 мин.

### Задача S.6. План оркестратора и витрина — из `plan` в `orchestrator`: у `plan` — план зарядной сети

*Фаза разделения · Jira EVC-106 · зависит от: S.1 · следующая: KS*

**Что сделать.** Перенести как есть (`phase-split.md`, «Файл → куда»), затем поправить ссылки и пути
витрины (`make_table.py` читает итоги из плана продукта, `--plan`); в `plan` — удалить перенесённое, ссылки
на него — текстом; часть 3 pre-commit hook'а `plan` (языки витрины) — только где витрина есть.

**Файлы.** `orchestrator/plan/`, `orchestrator/README*.md`, `orchestrator/site/`, `orchestrator/assets/`,
`orchestrator/tools/showcase/`, `orchestrator/docs/`; `plan/docs/plan.md`, `plan/docs/tasks/tasks.md`,
`plan/docs/README.md`, `plan/tools/git-hooks/pre-commit.sh`.

**Готово, когда:** `check_languages.py` и `make_table.py --check` проходят в `orchestrator`; в `plan` нет
перенесённых файлов.

**Ожидаемое время:** 40 мин.

### Контрольная точка KS. Проверки до и после, пробный прогон

*Фаза разделения · Jira EVC-106 · зависит от: S.1–S.6*

**Как проверить.**

| Проверка | До (`main`) | После |
|---|---|---|
| тесты hook'ов | `python -B -m unittest discover -s .claude/hooks/tests` в `ev-charging-lab` | то же в `orchestrator`, `-s hooks/tests` |
| тесты оркестратора | `python -m unittest discover -s tools/orchestrator/tests` | `-s tools/tests` в `orchestrator` |
| сборка и тесты зарядной сети | skill `build`: configure, build, `ctest` | то же |
| `status.py phases`, `times` | по `plan/docs/tasks/status.json` | из `orchestrator`, то же |
| `run_report.py --session` | ночной прогон 24.12.2026 | из `orchestrator`, те же таблицы |

**Пробный прогон** (один, по слову пользователя «запускай» 26.12.2026): `E:\ev-charging-tmp\smoke\` —
продукт `hello` на Python (git), голый `server.git` для `status.json`, план (одна фаза, две независимые
карточки — функция и её unittest — и контрольная точка), итоги, временная папка. Команды тестов — из
`orchestrator.json`. Запуск — `run_tasks.py` из `orchestrator`. Перед запуском — ни один hook не отвечает «ask».

**Готово, когда:** все проверки «после» равны «до»; пробный прогон закрыл фазу, итоги лежат в плане `hello`.

**Что получилось** (26.12.2026).

| Проверка | До (`main`) | После |
|---|---|---|
| тесты hook'ов | 92 OK | 94 OK (2 новых: файлы плагина, `orchestrator:tester`) |
| тесты оркестратора | 231 OK (из них 11 — тест `check-commit-msg.sh` продукта) | 234 OK в новом месте (220 прежних + 14 новых: настройка продукта, плагин) + 11 OK у продукта, в `tools/tests` |
| сборка и тесты зарядной сети | configure, build, `ctest`: 393 из 393 | 393 из 393 |
| `status.py phases`, `times` | по `plan/docs/tasks/status.json` | побайтно те же |
| `run_report.py --session` (ночной прогон 24.12.2026) | `phases.md`, `agents.md`, `tokens.md` | числа те же; отличаются время отчёта и две строки пояснения в `agents.md` без слов продукта |

Пробный прогон `hello` (`run_tasks.py` из `orchestrator`, плагин через `--plugin-dir`): одна сессия, 15 мин,
`Phase 1: closed`; 1.1 и 1.2 — `done` с первой попытки, K1 — `done`, 2 мелких замечания ревью в `problems.md`;
события агентов — `orchestrator:developer`, `orchestrator:tester`, `orchestrator:reviewer`, `orchestrator:card-checker`;
вердикты прочитаны hook'ом плагина; сводка — в плане `hello`, `docs/results/smoke/`; отказов в разрешениях нет.

Не обобщено: колонка «Tests in it, s» сводки читает итог `ctest` в логе слияния (для `unittest` — 0.0).
