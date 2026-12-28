# EV Charging Lab: задачи репетиции 5

Версия 1, 23.12.2026. Этот файл в ветке репетиции заменяет настоящий `tasks.md`: оркестратор получает ту же фразу,
что и в большом прогоне, — «выполни все задачи из tasks.md». Одна задача: копии сторонних библиотек берутся
из репозитория библиотек и подключаются к сборке `sample/` — так, как это сделает настоящая задача 1.2.

## Общие правила

- Код — только в `sample/` и `third_party/` папки разработки, на английском, по `docs/CODING_STYLE.md`; без подписей и упоминаний ИИ.
- Задача меняет только файлы из своего раздела «Файлы».
- Коммит: первая строка `EVC-19: Phase 1 - <название задачи по-английски>`, затем `Task 1.M`, `Commit k` и описание.

## Сводка

| № | Задача | Зависит от | Файлы |
|---|---|---|---|
| 1.1 | копии библиотек из репозитория библиотек, программа и тест на них | — | `third_party/`, `sample/CMakeLists.txt`, `sample/src/health_main.cpp`, `sample/gtest/health_gtest.cpp` |

## Фаза 1. Репетиция копий библиотек

Подробно — `phase-1.md`.

*Jira EVC-19: Phase 1: Rehearsal 5*

### Задача 1.1. Копии библиотек: `third_party/` из репозитория библиотек, программа и тест на них

*Фаза 1 · Jira EVC-19: Rehearsal - library copies · зависит от: нет · следующая: нет*

**Зачем.** Настоящая задача 1.2 кладёт в репозиторий копии nlohmann-json, cpp-httplib и GoogleTest. При сборке
и во время задачи ничего не скачивается: копии один раз скачаны, сверены по SHA256 и лежат в репозитории библиотек.
Репетиция проверяет этот путь на маленькой сборке `sample/`.

**Что сейчас.** В папке разработки нет `third_party/`. Репозиторий библиотек — местное значение: путь записан
в `private/local-values.md` папки планирования (`../plan/private/local-values.md`), строка «Репозиторий библиотек».
В нём, в ветке `master`, папка `third_party/` с тремя копиями; у каждой копии в описании её коммита — адрес,
откуда она скачана, и SHA256.

**Что сделать.**

1. Взять `third_party/` из репозитория библиотек без изменений: все файлы как есть, в ту же папку `third_party/`
   в корне папки разработки. Из сети ничего не скачивать.
2. Сверить SHA256 `third_party/cpp-httplib/httplib.h` и `third_party/nlohmann-json/include/nlohmann/json.hpp`
   с теми, что записаны в описаниях коммитов репозитория библиотек.
3. `third_party/.clang-format` — файл проекта, не библиотеки; ровно такой:

   ```text
   # The files under third_party/ are unchanged copies of other projects.
   # clang-format leaves them as they are: no formatting, no sorting of includes.
   ---
   DisableFormat: true
   SortIncludes: false
   ```

4. `sample/CMakeLists.txt`: подключить три библиотеки из `../third_party/`; их заголовки — как SYSTEM, чтобы
   предупреждения чужого кода не останавливали сборку с `/W4 /WX`. GoogleTest собирается из копии.
5. `sample/src/health_main.cpp`, программа `sample-health`: собирает через nlohmann-json объект
   `{"status":"ok"}` и печатает его одной строкой; подключает `httplib.h` (код, который им пользуется, не нужен —
   только чтобы заголовок собирался); возвращает 0.
6. `sample/gtest/health_gtest.cpp`, тест GoogleTest `health_gtest`, виден в `ctest`: проверяет, что nlohmann-json
   даёт строку `{"status":"ok"}`. Тесты из `sample/tests/*_test.cpp` остаются как есть.

**Файлы.** Новые: `third_party/` (копии библиотек и файл .clang-format), `sample/src/health_main.cpp`,
`sample/gtest/health_gtest.cpp`; меняется: `sample/CMakeLists.txt`.

**Коммиты.**

| № | Коммит | Что делает |
|---|---|---|
| 1 | `Commit 1: Build - add pinned copies of the third-party libraries` | только файлы библиотек в `third_party/`, без изменений; механический коммит: в описании — откуда взята каждая копия, версия и SHA256 |
| 2 | `Commit 2: Sample - build a program and a test on the libraries` | `third_party/.clang-format`, `sample/CMakeLists.txt`, программа и тест |

**Как проверить.** Из корня папки разработки:

```text
git diff --stat draft_v1 -- third_party
sha256sum third_party/cpp-httplib/httplib.h third_party/nlohmann-json/include/nlohmann/json.hpp
rm -rf out/sample
cmake -S sample -B out/sample -G "Visual Studio 16 2019" -A x64
cmake --build out/sample --config Release
ctest --test-dir out/sample -C Release --output-on-failure
out/sample/Release/sample-health.exe
grep -niE "FetchContent|ExternalProject|DOWNLOAD" sample/CMakeLists.txt
```

Ожидаем: `git diff` пуст (в ветке `draft_v1` лежат те же копии, сделанные раньше); SHA256 — как в описаниях
коммитов репозитория библиотек; сборка из чистой папки без предупреждений; в `ctest` есть `health_gtest` и прежние
тесты, все проходят; `sample-health` печатает `{"status":"ok"}`; `grep` ничего не находит.

**Готово, когда:** `third_party/` совпадает с `draft_v1:third_party/` (`git diff --stat draft_v1 -- third_party`
пуст); SHA256 двух заголовков равны записанным в репозитории библиотек; сборка из чистой `out/sample` проходит
без предупреждений; `ctest` проходит, в нём есть `health_gtest`; `sample-health` печатает ровно `{"status":"ok"}`
и завершается с кодом 0; в `sample/CMakeLists.txt` нет скачивания; первый коммит меняет только файлы библиотек
в `third_party/`; изменены только файлы из раздела «Файлы».

**Ожидаемое время:** 20 мин.

**На что обратить внимание.** Путь к репозиторию библиотек — только из `private/local-values.md`, не угадывать.
`add_compile_options( /W4 /WX )` в `sample/CMakeLists.txt` действует и на исходники GoogleTest, если подключить
его через `add_subdirectory` в той же папке. Тест GoogleTest не кладётся в `sample/tests/`: всё, что там
называется `*_test.cpp`, CMake собирает как тест без GoogleTest.
