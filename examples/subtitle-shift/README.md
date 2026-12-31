# Пример инструмента: «Сдвиг субтитров»

Субтитры отстают от речи или спешат. Инструмент берёт файл SRT, показывает, где окажется каждая реплика, отмечает те, что мешают друг другу или не успевают прочитаться, и делает новый файл. Прежний остаётся как был.

Это образец для своих инструментов. Порядок и правила — [docs/MAKE_A_TOOL.md](../../docs/MAKE_A_TOOL.md).

| Файл | Зачем |
| --- | --- |
| [pyproject.toml](pyproject.toml) | По нему BuildBible находит инструмент |
| [subtitle_shift/srt.py](subtitle_shift/srt.py) | Сама работа: чтение, сдвиг, замечания. О BuildBible не знает |
| [subtitle_shift/operations.py](subtitle_shift/operations.py) | Подключение: операция, действия экрана и агента, место в меню, значок |
| [subtitle_shift/guide.md](subtitle_shift/guide.md) | Памятка агенту |
| [subtitle_shift/ui/](subtitle_shift/ui) | Страница |
| [tests/test_srt.py](tests/test_srt.py) | Проверка самой работы |
| [tests/walk.py](tests/walk.py) | Путь человека по экрану: от файла до готового результата |

Посмотреть в деле: страница проекта → «Инструменты» → «Свои инструменты…» → «Добавить папку» → эта папка.

Проверить:

```sh
python -m pytest examples/subtitle-shift/tests -q -p no:cacheprovider
buildbible tool-check examples/subtitle-shift --memo
python tools/try_tool.py examples/subtitle-shift --files examples/subtitle-shift/tests/samples --walk examples/subtitle-shift/tests/walk.py --shots D:/projects/shots
```
