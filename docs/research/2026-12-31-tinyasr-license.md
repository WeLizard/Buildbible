# TinyASR: какая лицензия на закреплённом коммите

31.12.2026, карточка V-02 «Речь в текст».

**Вопрос.** В обзоре новых инструментов от 29.12.2026 у TinyASR ([github.com/dkaraush/tinyasr](https://github.com/dkaraush/tinyasr)) записана GPL-3.0, а GitHub показывает Apache-2.0. BuildBible скачивает модель и программу TinyASR с одного закреплённого коммита, поэтому важна лицензия именно на нём.

**Ответ: Apache-2.0, вместе с моделями.** GPL-3.0 тоже была, но раньше: 29.12.2026 автор сменил лицензию.

## Что где написано на коммите [c2e03f26](https://github.com/dkaraush/tinyasr/tree/c2e03f26442ab2e4b9e14c3919a85eede2f86d84)

| Место | Что написано |
|---|---|
| [`LICENSE`](https://github.com/dkaraush/tinyasr/blob/c2e03f26442ab2e4b9e14c3919a85eede2f86d84/LICENSE) | полный текст Apache License 2.0 |
| [`README.md`](https://github.com/dkaraush/tinyasr/blob/c2e03f26442ab2e4b9e14c3919a85eede2f86d84/README.md), раздел License | tinyasr вместе с файлами моделей в `models/` — Apache License 2.0; модели обучены в основном на YODAS v3 (ESPnet, CC BY 3.0); определение речи — Silero VAD (MIT) |
| [`Cargo.toml`](https://github.com/dkaraush/tinyasr/blob/c2e03f26442ab2e4b9e14c3919a85eede2f86d84/Cargo.toml) | `license = "Apache-2.0"` |
| API GitHub, `/repos/dkaraush/tinyasr/license` | `Apache-2.0` |

## История файла LICENSE

| Коммит | Время (UTC) | Что |
|---|---|---|
| [1e719246](https://github.com/dkaraush/tinyasr/commit/1e7192467cfecb66abdd5fd3a2928b06127c7e3f) | 2026-11-17 12:12 | файл появляется; лицензия GPL-3.0 |
| [ded454fb](https://github.com/dkaraush/tinyasr/commit/ded454fb883c967cbb970a866170ada4b7f85fc9) | 2026-12-29 12:33 | «License update from GPL-v3 to Apache 2.0» |
| [c2e03f26](https://github.com/dkaraush/tinyasr/commit/c2e03f26442ab2e4b9e14c3919a85eede2f86d84) | 2026-12-29 14:22 | закреплённый в BuildBible коммит; на 31.12.2026 совпадает с `main` |

Обзор, видимо, записал лицензию до смены 29.12. Закреплённый коммит сделан после неё.

## Что из этого следует для BuildBible

- В поставку BuildBible TinyASR не входит. Владелец скачивает его кнопкой «Скачать модель» с коммита c2e03f26. Каждый файл сверяется по git-хешу (`pack/engines/speech-tinyasr.json`). Рядом с моделью кладётся файл `LICENSE` того же коммита.
- Запись в `THIRD_PARTY_NOTICES.md`: TinyASR — Apache-2.0, данные обучения моделей — YODAS v3 (CC BY 3.0), Silero VAD — MIT.
- Программу TinyASR в сборке WebAssembly запускает пакет `wasmtime` (Apache-2.0 with LLVM exception) в отдельном Python.
- Если коммит когда-нибудь сменят, лицензию нужно проверить заново: до 29.12.2026 она была другой.
