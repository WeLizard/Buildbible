# Чужие программы, модели и службы

BuildBible не включает их в себя и ничего не ставит молча. Студия рассказывает, что есть под задачу, показывает источник и лицензию и помогает подключить то, что выбрали вы. Установка начинается только с вашего нажатия.

- **У каждой программы свой автор и своя лицензия.** Прочитайте её до установки и до продажи результата: часть моделей разрешена только для некоммерческой работы.
- **За выбор, установку и соблюдение условий отвечаете вы.** Авторы BuildBible не дают на чужие программы никаких гарантий и не отвечают за их работу, изменения и цену.
- **Названия и товарные знаки принадлежат их владельцам.** Упоминание не означает партнёрства или одобрения.
- **Платное отмечено.** Без него Студия работает: задачи, досье, просмотр, правка, свои редакторы и эффекты не требуют ни ключей, ни сети.

Код, который действительно входит в поставку, и его лицензии перечислены в [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Страница собрана из каталогов программы командой `python tools/programs_doc.py`; лицензии сверены 2026-12-31. Условия могли измениться, верьте странице автора.

## Модели и службы внутри инструментов

Их подключают в настройках инструмента: путь к своей установке или свой ключ.

| Что | Что даёт | Лицензия | Цена |
| --- | --- | --- | --- |
| [FLUX.2 Klein 9B](https://huggingface.co/black-forest-labs/FLUX.2-klein-9B) | картинка по словам и по образцу | FLUX Non-Commercial License: не для продажи результатов без отдельного разрешения; младшая модель Klein 4B — Apache-2.0 | бесплатно, на своём компьютере |
| [Wan 2.2](https://github.com/Wan-Video/Wan2.2) | ролик из картинки | Apache-2.0 | бесплатно, на своём компьютере |
| [MiniMax H3 (FreeVideo)](https://huggingface.co/MiniMaxAI/MiniMax-H3) | ролик из картинки | MiniMax H3 Community License | бесплатно, на своём компьютере |
| [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) | объёмная модель из картинки | MIT; у моделей, которые он берёт с собой, свои условия | бесплатно, на своём компьютере |
| [UltraTex](https://github.com/yiboz2001/UltraTex) | текстуры модели по картинке | MIT (код); базовые модели FLUX.1-dev и FLUX.2-Klein 9B — отдельные условия, возможны ограничения коммерческого использования | бесплатно, на своём компьютере |
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | увеличение картинки | BSD-3-Clause | бесплатно, на своём компьютере |
| [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) | предмет без фона и его маска | MIT (код и веса; автор отдельно пишет, что коммерческое применение разрешено, и отмечает, что это не юридический совет) | бесплатно, на своём компьютере |
| [BuildBible](https://github.com/WeLizard/BuildBible) | предмет с ровного фона, без нейросети | AGPL-3.0-or-later | бесплатно, на своём компьютере |
| [Kimodo](https://github.com/nv-tlabs/kimodo) | движение человека по словам и опорным позам | код Apache-2.0, веса — NVIDIA Open Model License | бесплатно, на своём компьютере |
| [GEM-X](https://github.com/NVlabs/GEM-X) | движение из ролика | код Apache-2.0; условия весов — на странице автора | бесплатно, на своём компьютере |
| [MotionBricks](https://github.com/NVlabs/motionbricks) | переход между позами | своя лицензия автора: прочитайте на его странице | бесплатно, на своём компьютере |
| [UniMate](https://github.com/Friedrich-M/UniMate) | движение по словам на своём скелете | MIT | бесплатно, на своём компьютере |
| [RGB MoCap](https://github.com/toyxyz/toyxyz_RGBMocap) | движение тела, кистей и лица из ролика | своя лицензия автора; модель тела SMPL-X закрыта для коммерческой работы без договора | бесплатно, на своём компьютере |
| [PhysFauna](https://github.com/yoharol/PhysFauna) | шаг, бег и стойка зверя на четырёх лапах из ролика | код MIT; веса CC BY-NC-SA 4.0 — только для некоммерческой работы | бесплатно, на своём компьютере |
| [SAM 3D Body](https://github.com/facebookresearch/sam-3d-body) | поза и движение тела из ролика | SAM License | бесплатно, на своём компьютере |
| [SAM 3.1](https://github.com/facebookresearch/sam3) | вода, лес, дороги и дома на снимке сверху | SAM License | бесплатно, на своём компьютере |
| [Newton](https://github.com/newton-physics/newton) | расчёт ткани | Apache-2.0 | бесплатно, на своём компьютере |
| [Gait Motion](https://github.com/na-bey/gait-motion) | ходьба и бег с нужной скоростью и шагом: углы шага — его, остальное посчитано в BuildBible | MIT | бесплатно, на своём компьютере |
| [Ajian Motion](https://github.com/Ajian-Motion/ajian-motion) | редактируемые жесты | MIT; у полного комплекта и проигрывателя свои ограничения (NOTICE.md) | бесплатно, на своём компьютере |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | текст речи со временем слов, своей моделью | Apache-2.0; модель распознавания — по её лицензии (GigaAM — MIT) | бесплатно, на своём компьютере |
| [TinyASR](https://github.com/dkaraush/tinyasr) | текст речи со временем слов и знаками препинания, без видеокарты | Apache-2.0, вместе с моделями; Silero VAD — MIT | бесплатно, на своём компьютере |
| [Codex](https://openai.com/codex/) | картинка по словам и образцам | условия OpenAI | нужна подписка ChatGPT |
| [Gemini API](https://ai.google.dev/) | картинка по словам и образцам | условия Google | платно, по вашему ключу |
| [Tripo API](https://platform.tripo3d.ai/) | объёмная модель из картинки | условия Tripo | платно, по вашему ключу |

## Программы, которые Студия узнаёт и открывает

Если они уже стоят на компьютере, файл проекта открывается в них одним нажатием.

| Программа | Что даёт |
| --- | --- |
| [Blender](https://www.blender.org/download/) | 3D-редактор: моделирование, скульптинг, развёртка, риг, анимация, рендер |
| [Krita](https://krita.org/en/download/) | Растровый редактор: рисование, концепты, правка текстур |
| [OrcaSlicer](https://github.com/SoftFever/OrcaSlicer/releases) | Слайсер для 3D-печати: подготовка моделей, профили принтеров и материалов |
| [ComfyUI](https://github.com/comfyanonymous/ComfyUI) | Генерация изображений и видео локальными моделями; графовый редактор и HTTP API |
| [Unity](https://unity.com/download) | Движок и редактор игр: сцены, скрипты на C#, сборка под компьютер, телефон и браузер |
| [Godot](https://godotengine.org/download/) | Открытый движок и редактор 2D- и 3D-игр |
| [Unreal Engine](https://www.unrealengine.com/download) | Движок и редактор 3D-игр с реалистичной картинкой |
| [FreeCAD](https://www.freecad.org/downloads.php) | Открытая CAD-программа: параметрические модели и чертежи |
| [KiCad](https://www.kicad.org/download/) | Схемы и печатные платы |
| [Arduino IDE](https://www.arduino.cc/en/software/) | Сборка прошивки и загрузка на плату |
| [Bambu Studio](https://bambulab.com/en/download/studio) | Слайсер для 3D-печати: подготовка моделей, профили принтеров и материалов |
| [PrusaSlicer](https://www.prusa3d.com/page/prusaslicer_424/) | Слайсер для 3D-печати: подготовка моделей, профили принтеров и материалов |
| [DaVinci Resolve](https://www.blackmagicdesign.com/products/davinciresolve) | Монтаж видео, цветокоррекция и звук |
| [Audacity](https://www.audacityteam.org/download/) | Запись и правка звука |
| [Android Studio](https://developer.android.com/studio) | Сборка и проверка приложений для Android |

## Каталог: skills, MCP-серверы и открытые программы

Записей в каталоге: 155. Источник каждой закреплён на проверенной версии. Студия советует из них под ваш проект.

### 3D и игры

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Blender MCP](https://github.com/ahujasid/mcp-for-blender) | Агент управляет Blender: создаёт и меняет объекты, материалы, сцены | MIT |
| [MCP for Unity](https://github.com/CoplayDev/unity-mcp) | Агент работает с редактором Unity: сцены, объекты, скрипты, консоль | MIT |
| [Kimodo](https://github.com/nv-tlabs/kimodo) | Генерация движений персонажей и гуманоидных роботов по тексту и ключевым ограничениям | код Apache-2.0; веса SOMA/G1 — NVIDIA Open Model License, SMPLX — NVIDIA R&D Model License; условия выбранных весов проверяются отдельно |
| [glTF Transform](https://github.com/donmccurdy/glTF-Transform) | Проверка и оптимизация GLB/glTF: отчёт о модели, удаление лишних данных, сжатие геометрии и текстур, обработка анимаций, подготовка ассетов. | MIT |
| [Awesome GameDev Agent Skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills) | 77 переносимых skills для игр: уровни, камера, игровое ощущение, физика, процедурная генерация, производительность, art direction и ассеты, плюс отдельные skills для Unity, Godot, Unreal и веб-движков. Выбраны 15 независимых от движка и для Unity | Apache-2.0 |
| [Blender Agent Skills (Blender 5.2+)](https://github.com/EL4CTEO/blender-skills) | 22 skills для Blender 5.2: основа для работы с bpy, Geometry Nodes, оптимизация под игровой движок (LOD, бюджеты), проверка ассета, экспорт в Unity, Unreal, Godot, USD, материалы, запекание, риггинг, анимация. Выбраны 5 основных | MIT |
| [Blender Game Skills: изображение в 3D-ассет](https://github.com/majidmanzarpour/blender-game-skills) | Один skill: из референсов (концепт-арт, фото, развороты) построить игровой 3D-ассет в Blender поэтапно, каждый этап проверяется рендером и замерами против референса; риггинг, анимация, экспорт GLB или FBX | MIT |
| [94 Specialist Blender Skills](https://github.com/arjun988/blender-skills) | 94 узких skills для Blender через MCP: моделирование, процедурное моделирование (procedural-modeling: Geometry Nodes, здания, дороги, трубы, кабели), топология, UV, материалы, свет, риггинг, анимация, экспорт в движки | MIT |
| [Claude Code Game Studios](https://github.com/Donchitos/Claude-Code-Game-Studios) | Шаблон игровой студии для Claude Code: 49 ролей-агентов (дизайн, программирование, QA, аудио, UI), 74 папки с SKILL.md (README называет 72), 15 hooks, правила, наборы специалистов по Godot, Unity и Unreal | MIT |
| [Godot MCP](https://github.com/Coding-Solo/godot-mcp) | Агент запускает редактор Godot, запускает проект, читает отладочный вывод и ошибки, управляет сценами и узлами, управляет UID (Godot 4.4+) | MIT |
| [mcp-unreal (Unreal Engine 5.7)](https://github.com/remiphilippe/mcp-unreal) | 49 инструментов: сборка и тесты проекта без окна, правка акторов и Blueprint, процедурные меши, поиск по документации UE; один бинарный файл на Go | Apache-2.0 |
| [Mr. Mak: skills для игровых проектов](https://github.com/witnesstodark/mr-mak-workspace) | 20 коротких skills в .agents/skills: планирование, передача задачи, проектирование игровых уровней, маршрутизация 3D-работ, материалы и запекание, анимация и интеграция, VFX, UI, аудио, визуальная проверка игровых изменений. Полезны около 12 | MIT |
| [anymove](https://github.com/patch-gg/anymove) | Снимает движение для любого существа с одного ИИ-видео: две камеры в кадре, считывание суставов, подгонка скелета и выдача анимации в GLB | Apache-2.0 (код); имя и знак Patch не входят в лицензию |
| [Scenario для Blender](https://github.com/scenario-labs/blender-plugin) | Расширение Blender: ИИ-картинки, видео, 3D-модели, PBR-материалы, звук и панорамы прямо во вьюпорте, плюс локальный MCP-сервер для агента | GPL-3.0-or-later (только как внешняя программа; код в BuildBible не копировать) |
| [trellis.cpp (TRELLIS.2 без Python)](https://github.com/pwilkin/trellis.cpp) | Из одной картинки делает 3D-модель с UV-текстурой и PBR в GLB: готовый установщик «Trellis Studio» или CLI/HTTP-сервер, который держит модель в памяти | MIT (код); веса TRELLIS.2 и сторонние модели (BiRefNet, DINOv3) имеют свои условия — проверить перед использованием в продукте |
| [SculptForge](https://github.com/islandmed/SculptForge) | Свободная программа для скульптинга: плотные сетки, ретопология, покраска, LOD-цепочки, блендшейпы, мост в Blender; есть встроенный MCP-сервер | GPL-3.0 |
| [video2rig](https://github.com/canitcode/video2rig) | Переносит движение из ИИ-видео вашей модели на ваш риг в Blender: получается обычный Action, который можно править и экспортировать в glTF или FBX | AGPL-3.0 (код; сделанные с его помощью анимации принадлежат автору по README); веса трекера Apache-2.0 |
| [Video to Blender: процедурные ноды](https://github.com/gokayfem/video-to-blender) | Skill, по которому агент собирает редактируемые узловые системы Blender (Geometry Nodes, шейдеры, композитор) с проверенной библиотекой узлов и проверками готовности | MIT |
| [ref2game: картинка в играбельный 2D-прототип](https://github.com/studioigor/ref2game) | Skill: из скриншота или арта агент собирает играбельный 2D-прототип в браузере — арт генерируется кусками, движение делает код (риги, ветер, свет, частицы, камера) | MIT |
| [Three.js Awesome Graphics Agent Skills](https://github.com/scottstts/Threejs-Awesome-Graphics-Agent-Skills) | 24 skills по графике Three.js: свет, PBR, шейдеры TSL и WebGPU, вода, облака, атмосфера, тени, постобработка, тональная коррекция и проверка кадров | MIT |
| [UltraTex](https://github.com/yiboz2001/UltraTex) | Научный код текстурирования 3D-моделей: многовидовая диффузия 2048×2048 на FLUX.1-dev или FLUX.2-Klein с LoRA и обучением; веса для албедо и металличности-шероховатости | MIT (код); базовые модели FLUX.1-dev и FLUX.2-Klein 9B — отдельные условия, возможны ограничения коммерческого использования |
| [SUPRA-Tex](https://github.com/Supra-3D/SUPRA-Tex) | Из одной картинки делает 3D-модель с PBR-текстурами (базовый цвет, металличность, шероховатость) с точным совпадением деталей и надписей, а также текстурирует готовую сетку | MIT (код и веса 3D-достройки); адаптер материалов — Qwen Research License (некоммерческая); DINOv3 — своя лицензия |
| [Mixar (исходники приложения)](https://github.com/Mixar-AI/mixar-app) | ИИ-редактор 3D на основе Blender 5.2: агент в чате, слоистая покраска текстур, генерация 3D по тексту и картинке, мудборд, поиск ассетов | GPL-3.0-or-later |
| [Instant Meshes](https://github.com/wjakob/instant-meshes) | Перестраивает сетку модели в ровные четырёхугольники или треугольники | BSD-3-Clause |
| [QuadriFlow](https://github.com/hjwdzh/QuadriFlow) | Строит квадратную сетку из треугольной | README называет MIT, текст LICENSE.txt — вариант BSD; часть Eigen в сборке по умолчанию под LGPL |
| [AutoRemesher](https://github.com/huxingyi/autoremesher) | Автоматически превращает плотную сетку в квадратную | MIT (у зависимостей свои лицензии) |
| [RetopoFlow](https://github.com/CGCookie/retopoflow) | Инструменты ручной ретопологии внутри Blender | GPL-3.0 (код); остальные материалы репозитория под GPL не подпадают |
| [UniMate](https://github.com/Friedrich-M/UniMate) | По тексту анимирует скелеты разного строения: людей, животных, предметы | Код MIT; веса CC-BY-NC-4.0 |
| [MotionBricks](https://github.com/NVlabs/MotionBricks) | Генерирует и сшивает движения персонажа в реальном времени по заданным позам и целям (не по свободному тексту) | Код Apache-2.0; модели NVIDIA Open Model Agreement; примеры движений — только для оценки технологий NVIDIA |
| [HY-Motion 1.0](https://github.com/Tencent-Hunyuan/HY-Motion-1.0) | Делает движение человека по тексту | Tencent HY-Motion 1.0 Community License; не действует в ЕС, Великобритании и Южной Корее |
| [MoMask](https://github.com/EricGuo5513/momask-codes) | Делает и редактирует движение человека по тексту | MIT (код); у SMPL, SMPL-X и наборов данных свои лицензии |
| [GEM-X](https://github.com/NVlabs/GEM-X) | Восстанавливает движение тела и рук по видео | Код Apache-2.0 (часть файлов OpenMDW-1.1); веса NVIDIA Open Model License |
| [SAM 3D Body](https://github.com/facebookresearch/sam-3d-body) | По одной картинке восстанавливает позу и форму всего тела, с руками | SAM License (код и веса) |
| [GVHMR](https://github.com/zju3dv/GVHMR) | Восстанавливает движение человека по видео в мировых координатах | GVHMR Project Registration License 1.0; SMPL и SMPL-X — отдельные лицензии |
| [MediaPipe Face Landmarker](https://github.com/google-ai-edge/mediapipe) | По камере или видео даёт точки лица, коэффициенты мимики (blendshapes) и положение головы | Apache-2.0 (репозиторий MediaPipe); лицензия файла модели отдельно не проверена |
| [NVIDIA Audio2Face-3D](https://github.com/NVIDIA/Audio2Face-3D-SDK) | Делает анимацию лица и губ по звуку речи | SDK и плагины MIT; обучающий код Apache; модели NVIDIA Open Model License; NIM — отдельная лицензия NVIDIA |
| [OpenSeeFace](https://github.com/emilianavt/OpenSeeFace) | Следит за лицом по вебкамере и передаёт точки и положение головы по UDP, например в Unity | BSD-2-Clause (код и модели); у библиотек в сборках свои лицензии |
| [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) | По картинке делает 3D-модель с PBR-материалами | MIT (код и веса); DINOv3, RMBG-2.0, nvdiffrast и nvdiffrec имеют свои условия |
| [Hunyuan3D 2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1) | По картинке делает форму модели и PBR-текстуры | Tencent Hunyuan 3D 2.1 Community License; не действует в ЕС, Великобритании и Южной Корее |
| [Pixal3D](https://github.com/TencentARC/Pixal3D) | По одной или нескольким картинкам делает 3D-модель, ближе к исходному ракурсу | MIT, Tencent (код и веса); у сторонних компонентов свои лицензии |
| [TripoSG](https://github.com/VAST-AI-Research/TripoSG) | По картинке или наброску делает форму 3D-модели | MIT (код и веса); демо-удаление фона RMBG-1.4 некоммерческое |
| [Conceptual Smooth Rigging](https://github.com/gokayfem/conceptual-smooth-rigging) | Агент чинит риг и движение в Blender: колено и локоть не сминаются, стопы не скользят, руки попадают на предмет. Результат проверяет замерами по всему движению и кадрами с двух сторон | MIT (инструкции, тексты заданий и свой код); у встроенных дополнений Blender свои условия, а модели, текстуры, движения и звук из примеров под MIT не входят |
| [Анимация и короткие фильмы в Blender: 13 навыков](https://github.com/remi-kailli/blender-procedural-animation-skill) | Агент ведёт короткий фильм в Blender от замысла до ролика: модель, риг, игра тела, касания рук, свет, монтаж, проверка. Отдельно — 35 листков «движение кажется неправильным»: нет веса, рука как палка, всё встаёт разом | MIT (навыки, скрипты и документы); персонажи, кадры, фильмы и голоса из папки media под MIT не входят, все права у автора |
| [3d-artist: сцена или персонаж по картинке](https://github.com/studioigor/3d-artist-skill) | Агент строит в Blender сцену или персонажа по картинке, накладывает сетку на образец и на свой кадр, находит расхождения и исправляет их | MIT |
| [LCQRemesh](https://github.com/3dlg-hcvc/lcqremesh) | Превращает плотную сетку в ровную из четырёхугольников, с кольцами вокруг глаз, рта и суставов | Apache-2.0 |
| [Pose Lab 2](https://github.com/BenderBlender/Pose_Lab_Studio) | Расставить манекены и предметы, выбрать позу и камеру и снять кадр-образец для рисунка или видео | MIT |
| [StableGen](https://github.com/sakalond/StableGen) | Раскрашивает модель или целую сцену в Blender по описанию и картинке: снимает её с нескольких сторон и переносит рисунок на поверхность | GPL-3.0 (дополнение; у моделей свои условия) |
| [EZ-Tree](https://github.com/dgreenheck/ez-tree) | Выращивает деревья по настройкам: ствол, ветви, листва, возраст | MIT |
| [Game-Anything](https://github.com/HKUDS/Game-Anything) | Агент собирает браузерную игру по теме или эскизу: уровни, проверка прохождения, баланс, сохранения | MIT |
| [TreeGen Studio](https://github.com/SamG-Coder/ProcThreeTree) | Выращивает деревья, кусты, цветы, грибы и камни из 2290 готовых пород: возраст, ветви, листва, ветер, облегчённые виды для дали. Собирает из них сцену | MIT |
| [Crayon Humans](https://github.com/hyp3rclaw/crayon-humans) | Собирает человека из готовых частей: тело, лицо, кожа, волосы, одежда и больше двух тысяч движений. Лепка рукой, лицо по фотографии | Apache-2.0 (код); CC BY 4.0 (готовые люди и персонажи, нужна подпись «Made with Crayon Humans by Crayon»); GPL-3.0 (дополнение для Blender) |

### Видео и звук

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [FFmpeg Skill](https://github.com/kajisho5/ffmpeg-skill) | 42 локальные операции над видео и звуком: нарезка, сборка, субтитры, нормализация громкости, экспорт и проверка результата; доступны скриптами и через MCP. | MIT (код набора); лицензия FFmpeg зависит от его сборки |
| [WhisperX](https://github.com/m-bain/whisperX) | Расшифровывает речь, уточняет таймкоды слов, экспортирует субтитры и при отдельном включении размечает смену говорящих | BSD-2-Clause (код); модели распознавания, выравнивания и диаризации имеют отдельные лицензии |
| [Blockout](https://github.com/wassermanproductions/blockout) | Предвизуализация сцен: серые макеты по реальным размерам, актёры и камера по точкам на таймлайне, выдача референса с картой глубины и подготовленным ComfyUI-графом | Apache-2.0 (при распространении сохранять NOTICE); в Windows-сборку входит FFmpeg под GPL-3.0-or-later как отдельный компонент |
| [Circle Take](https://github.com/wassermanproductions/circle-take) | Комната просмотра дублей для ИИ-видео: дубли по планам, локальные проверки (дрейф персонажа, мерцание, анатомия, непрерывность), сравнение, выбор лучших и список пересъёмок с точными промптами и сидами | Apache-2.0; веса моделей скачиваются при первом запуске из OpenCV Zoo и MediaPipe под их лицензиями |
| [ScriptBreak](https://github.com/wassermanproductions/scriptbreak) | Разбор сценария: сцены, персонажи, локации, реквизит, шот-лист, таймлайн, график съёмок и Day Out of Days, экспорт «самовыполняющихся» промпт-паков для любой нейросети | Apache-2.0 (NOTICE требует сохранить авторство) |
| [Master Canvas](https://github.com/wassermanproductions/master-canvas) | Локальная доска предпродакшена для ИИ-видео: карточки шотов, промпты, референсы, порядок кадров и пакеты передачи (Markdown, JSON, HTML-раскадровка, PDF, ZIP) | MIT |
| [Slate (студия промптов для ИИ-кино)](https://github.com/wassermanproductions/slate) | Студия подготовки промптов: проект, сцены, шоты, «библия» фильма, планы покрытия, непрерывность, музыка и голоса; собирает промпты под выбранный генератор | Apache-2.0 (NOTICE требует сохранить авторство) |
| [Wan 2.2](https://github.com/Wan-Video/Wan2.2) | Делает видео из картинки или текста, до 720p | Apache-2.0 (код и модели) |
| [LTX-2 (LTX-2.5)](https://github.com/Lightricks/LTX-2) | Делает видео со звуком из картинки или текста | Код Apache-2.0; веса LTX-2.5 — LTX-2.x Community License (LTX-2.3 — LTX-2 Community License) |
| [HunyuanVideo 1.5](https://github.com/Tencent-Hunyuan/HunyuanVideo-1.5) | Делает видео из картинки или текста | Tencent Hunyuan Community License; не действует в ЕС, Великобритании и Южной Корее |
| [MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) | Делает видео со звуком из текста, картинок, видео и звука | MiniMax H3 Community License; не действует в ЕС, Великобритании, Южной Корее и США |
| [SeedVR2 (узел ComfyUI)](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler) | Увеличивает и восстанавливает видео и картинки | Apache-2.0 (узел, код и веса ByteDance SeedVR2) |
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | Увеличивает картинки и видео с восстановлением деталей | BSD-3-Clause |
| [FlashVSR](https://github.com/OpenImagingLab/FlashVSR) | Увеличивает разрешение видео одношаговой диффузией | Apache-2.0 (код и веса v1.1) |
| [TAPNet / BootsTAPIR](https://github.com/google-deepmind/tapnet) | Следит за выбранными точками по всему видео | Apache-2.0 (код и веса) |
| [CoTracker3](https://github.com/facebookresearch/co-tracker) | Следит за множеством точек на видео | CC-BY-NC-4.0 (основная часть; отдельные файлы MIT и Apache-2.0) |
| [C++ Motion Guide](https://github.com/cth9191/cpp-motion-guide) | Черновик ролика из простых фигур до платной генерации: агент пишет сцену по списку планов, а вы получаете немое видео 1080p с движением камеры и склейками. Его дают видео-модели как образец движения | MIT |
| [AI Video Library](https://github.com/Aaryan6/ai-video-library) | Больше 490 готовых титров, переходов, фонов, звуков и мелодий для роликов: выбираете на странице, меняете слова и цвета, агент собирает из них видео | MIT (код, шаблоны, звуки и музыка); GSAP, шрифты и значки — на своих условиях; фотографии CC0 или общественное достояние; темы с пометкой coming soon под MIT не входят |
| [Handy](https://github.com/cjpais/Handy) | Зажал клавишу, сказал — текст появился в том окне, где стоит курсор | MIT (программа; у моделей распознавания свои условия) |
| [Speech Studio](https://github.com/timoncool/speech-studio) | Озвучивает текст готовыми и своими голосами: реплика, диалог, книга. Расставляет ударения и «ё» в русском. Переводит записи в текст с разделением по людям | MIT по тексту файла; GitHub лицензию не распознаёт, у моделей и голосов условия свои |
| [FreeVideo](https://github.com/FlashML-org/FreeVideo) | Видео со звуком из текста, картинок и коротких примеров на обычной видеокарте; холст, где кадры складываются в ролик | Apache-2.0 (программа; у видеомоделей свои условия, у MiniMax H3 — отдельные) |
| [rea-video](https://github.com/JuneYaooo/rea-video) | Раскладывает любой ролик на планы: что снято, что сделано нейросетью, что кодом, и как это повторить | Apache-2.0 |

### Для любого проекта

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Anthropic Skills](https://github.com/anthropics/skills) | 19 skills и один шаблон: создание skills, проверка веб-интерфейса, построение MCP-серверов, дизайн фронтенда и работа с документами | по skill: часть Apache-2.0 (skill-creator, frontend-design и др.), документные (docx, pdf, pptx, xlsx) — © Anthropic, все права защищены |
| [Superpowers](https://github.com/obra/superpowers) | 15 skills дисциплины разработки: разработка через тесты, систематическая отладка, проработка идеи, планирование и выполнение планов, ревью | MIT |
| [Everything Claude Code (ECC)](https://github.com/affaan-m/ECC) | Большой набор для Claude Code и других клиентов: 311 skills в папке skills (с переводами — более тысячи SKILL.md), агенты, команды, hooks | MIT |
| [Playwright MCP](https://github.com/microsoft/playwright-mcp) | Агент управляет браузером: открывает страницы, кликает, заполняет формы, делает снимки — для проверки веб-интерфейсов | Apache-2.0 |
| [Context7](https://github.com/upstash/context7) | Актуальная документация библиотек и API для агента, вместо устаревших знаний модели | MIT |
| [GitHub MCP Server](https://github.com/github/github-mcp-server) | Issues, pull requests, CI, ревью и код на GitHub как инструменты агента | MIT |
| [MCP reference servers](https://github.com/modelcontextprotocol/servers) | Эталонные серверы: файловая система, git, загрузка веб-страниц, память, время, последовательное рассуждение | Apache-2.0 для новых и перелицензированных вкладов; MIT для остальных исходных вкладов; документация CC-BY-4.0 |
| [Cline](https://github.com/cline/cline) | Агент-помощник для программирования в VS Code, JetBrains и командной строке, который работает с моделями разных поставщиков (в том числе DeepSeek, Qwen, локальные через Ollama) и MCP-серверами; мост, чтобы подключить эти модели к тем же MCP, что и Claude или Codex | Apache-2.0 |
| [Стиль ответов: следующее действие первым](https://github.com/ayghri/i-have-adhd) | Один skill, меняющий форму ответов агента для читателя, которому трудно держать внимание: следующее действие в начале, пронумерованные шаги, повтор текущего состояния, без отступлений, конкретные оценки времени, видимые достижения | MIT |
| [Grill Me: интервью по плану](https://github.com/mattpocock/skills) | Два skills: «grill-me» запускает «grilling» — агент допрашивает владельца по плану или замыслу, выстраивает дерево решений и задаёт все вопросы текущего уровня сразу, с рекомендуемым ответом на каждый, пока не будет общего понимания | MIT |
| [Roast Me: разбор собственных промптов](https://github.com/ericrisco/rsc-harness) | Один skill: по журналам прошлых сессий агента (Claude, Codex, Gemini) оценивает качество формулировок и расход вычислений, называет вредные привычки, составляет памятку выбора модели под тип задачи | MIT |

### Графика и видео

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [SAM 2 / SAM 2.1](https://github.com/facebookresearch/sam2) | Получает маски объектов по точкам или рамке на изображении и переносит выделение по кадрам видео; поддерживает несколько объектов | Apache-2.0 для кода и официальных весов; сторонние компоненты имеют отдельные условия |
| [Mago Studio](https://github.com/MagoStudio/MagoStudio) | Настольный ИИ-видеоредактор: от сценария и раскадровки до согласованных сцен, перерисовка видео с масками, версии и ревью; рендер на своей видеокарте через ComfyUI | AGPL-3.0-only (только как внешняя программа; код в BuildBible не копировать) |
| [SuperUltimateVaceTools](https://github.com/bbaudio-2025/ComfyUI-SuperUltimateVaceTools) | Узлы ComfyUI для модели Wan 2.1 VACE: увеличение видео по частям (в пространстве и во времени) и генерация длинных видео с переходами и несколькими видами управления | GPL-3.0 (только как внешняя программа; код в BuildBible не копировать) |
| [Motion Previs Studio](https://github.com/wassermanproductions/motion-previs-studio) | По видео-референсу собирает пакет для предвизуализации: поза (OpenPose BODY_25), глубина, края, маски, решение движения камеры и скрипты импорта в Blender | Apache-2.0 (NOTICE требует сохранить авторство) |
| [Storyboard Reference Studio](https://github.com/wassermanproductions/storyboard-reference-studio) | Из видео и картинок делает раскадровку: нарезка кадров по сменам плана, перекадрирование, стрелки движения камеры, аниматик MP4, PDF и CSV шот-листа, промпты для шести генераторов | Apache-2.0 (NOTICE требует сохранить авторство) |
| [HyperFrames](https://github.com/heygen-com/hyperframes) | Ролик из кода страницы: заставки, объяснения, титры, ожившие числа. Агент пишет сцены, на выходе видео | Apache-2.0 |
| [OpenMotion](https://github.com/nexu-io/openmotion) | Разбирает ролик-образец на планы и переходы и собирает такой же со своими цветами, надписями и картинками | Apache-2.0 |
| [Nano Code2Video](https://github.com/NVlabs/nanolize) | Учит агента писать кодом короткие трёхмерные сцены с камерой и звуком | Apache-2.0 |
| [Motion Design Skill](https://github.com/lottiefiles/motion-design-skill) | Правила движения для агента: когда ускоряться, чем отличается важное от второстепенного, сколько держать паузу | MIT |
| [FilmCraft](https://github.com/storytold/filmcraft) | Открытый монтаж: дорожки, цвет, звук. Управлять может и человек, и агент | Apache-2.0 |

### Изображения

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | Графовый редактор генерации изображений и видео локальными моделями, с HTTP API для автоматизации | GPL-3.0 |
| [InvokeAI](https://github.com/invoke-ai/InvokeAI) | Студия генерации и дорисовки изображений с холстом и слоями, с веб-интерфейсом и API | Apache-2.0 |
| [Krita AI Diffusion](https://github.com/Acly/krita-ai-diffusion) | Генеративная правка выделенных областей прямо в Krita: дорисовка, референсы, управление по линиям и глубине, локальные модели через ComfyUI. | GPL-3.0 (код плагина); лицензия каждой используемой модели проверяется отдельно |
| [ComfyUI ProPost](https://github.com/digitaljohn/comfyui-propost) | Пять узлов ComfyUI для постобработки: плёночное зерно, виньетка, радиальное размытие, размытие по карте глубины, применение LUT | MIT |
| [rgthree-comfy](https://github.com/rgthree/rgthree-comfy) | Набор узлов и улучшений для ComfyUI: Power Lora Loader, быстрое включение и отключение групп, сравнение картинок, Context-узлы, Power Puter, аккуратные ссылки | MIT |
| [Ink Studio](https://github.com/praisesora/inkstudio) | Рисование, комиксы и покадровая анимация: больше сотни кистей, линии, которые можно менять после рисования, страницы с панелями, 3D-манекены для поз. Открывает файлы Photoshop, Clip Studio, Krita и Procreate | GPL-3.0; скелет для поз — CC BY 4.0, остальные 3D-фигуры — CC0 |
| [Upscayl](https://github.com/upscayl/upscayl) | Увеличивает картинки нейросетью: одну или целую папку, с выбором модели и сравнением | AGPL-3.0 |
| [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) | Отделяет предмет от фона по тонкому краю: волосы, листья, спицы. Даёт прозрачную картинку или маску | MIT (код и веса; автор отдельно пишет, что коммерческое применение разрешено, и отмечает, что это не юридический совет) |
| [Kandinsky ImageSR 2.0](https://github.com/KandinskyLab/Kandinsky-Image-SR) | Чистит картинку в том же размере и увеличивает вдвое и вчетверо; дорисовывает мелкие детали | MIT |
| [AI Toolkit](https://github.com/ostris/ai-toolkit) | Обучает свою надстройку к генератору картинок или видео: один персонаж, один стиль | MIT (программа; у обучаемых моделей свои условия) |

### Архитектура и градостроение

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Gridline: skills для архитектурных проектов](https://github.com/MakeItEzzz555/Gridline) | 30 skills для архитектурной и строительной работы: координация дисциплин, концепт и схемы, участок и инженерные сети, конструкции, интерьеры, оболочка здания, чертежи DXF/SVG, проверка и критика комплекта. Из набора выбраны 10 основных | MIT |
| [Urban Design Skills](https://github.com/Abhinavbwj/Urban-Design-Skills-Claude) | 18 skills по градостроительному проектированию: анализ участка, генеральный план, улицы и пересечения, общественные пространства, оценка вариантов по критериям. Выбраны 5 основных | MIT |
| [BlenderGIS](https://github.com/domlysz/BlenderGIS) | Дополнение Blender: импорт геоданных (Shapefile, GeoTIFF, OpenStreetMap XML), карты-подложки внутри 3D-вида, рельеф по данным SRTM и других источников, здания и дороги из OpenStreetMap | GPL-3.0 (отдельное дополнение Blender; код в проект не копировать) |
| [Bonsai (BIM в Blender, IfcOpenShell)](https://github.com/IfcOpenShell/IfcOpenShell) | Дополнение Blender для BIM: стены, перекрытия, проёмы, помещения как объекты IFC, инженерные системы, проверка коллизий, чертежи; библиотека IfcOpenShell для чтения и записи IFC | GPL-3.0 для дополнения Bonsai; библиотека IfcOpenShell — LGPL-3.0 |
| [Bonsai BIM Skills](https://github.com/ProfRino/bonsai-bim-skills) | 7 skills для программной сборки IFC-моделей в Blender с Bonsai: настройка проекта, стены, проёмы, крыши, лестницы, помещения и сетка, чертежи; около 50 накопленных правил обхода ошибок | GPL-3.0 |
| [Pascal Editor](https://github.com/pascalorg/editor) | Открытый 3D-редактор зданий в браузере или из командной строки; агент строит и меняет здание через локальный MCP | MIT |

### Документы и данные

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Docling](https://github.com/docling-project/docling) | Разбирает PDF и сканы с учётом порядка чтения, таблиц и формул; извлекает документы в Markdown и структурированный JSON | MIT; лицензии используемых моделей проверяются отдельно |
| [MarkItDown](https://github.com/microsoft/markitdown) | Лёгкое преобразование офисных файлов, PDF, таблиц и HTML в Markdown для чтения и последующего анализа | MIT |
| [DuckDB](https://github.com/duckdb/duckdb) | SQL-анализ CSV, JSON и Parquet прямо на диске, объединение и проверка больших таблиц без отдельного сервера базы данных | MIT |
| [Cork Board](https://github.com/wassermanproductions/cork-board) | Стена карточек для сюжета: акты, сцены, арки персонажей по сценам, 25 готовых структур; экспорт в план, список сцен, Fountain и JSON; управление агентом через MCP | Apache-2.0 (при распространении сохранять NOTICE) |
| [Knowledge Compiler](https://github.com/GoogleCloudPlatform/knowledge-compiler) | Агент собирает из презентаций, PDF, документов Word и Excel, страниц и рабочих разговоров базу связанных заметок со ссылками на источники. Есть поиск, проверка битых ссылок и карта связей | Apache-2.0 |
| [Filee](https://github.com/KnifeLemon/Filee) | Переводит больше трёхсот видов файлов друг в друга: картинки, PDF, документы, таблицы, видео, звук, книги. Файлы просто перетаскивают | MIT (сама программа; подключаемые движки для отдельных видов файлов имеют свои условия) |

### Графика и 3D

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Material Maker](https://github.com/RodZill4/material-maker) | Создаёт процедурные PBR-материалы и кисти графом узлов, позволяет красить 3D-модель и экспортировать карты материала | MIT; загружаемые материалы и кисти имеют отдельные лицензии |
| [xatlas](https://github.com/jpcy/xatlas) | Автоматически строит UV-развёртку и упаковывает UV-острова для запекания света или текстур; умеет переупаковывать существующие UV | MIT (библиотека); примеры и сторонние компоненты имеют собственные уведомления |
| [Open3D](https://github.com/isl-org/Open3D) | Обрабатывает облака точек и меши: уменьшает плотность, вычисляет нормали, выделяет плоскости и кластеры, фильтрует и упрощает геометрию | MIT; сторонние компоненты и данные проверяются отдельно |
| [SubCraft](https://github.com/Aalzard/subcraft) | Свободная программа для рисования текстур прямо на 3D-модели в духе Substance Painter: слои, маски, генераторы, умные материалы, запекание, экспорт PBR-карт | Apache-2.0 или MIT (на выбор) |
| [Blender to Web](https://github.com/cth9191/blender-to-web) | Агент строит подробную модель по таблице размеров и выкладывает её живой страницей | MIT |

### Музыка и звук

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5) | Локальная генерация музыки и вокала, варианты по описанию, изменение участка аудио и обработка референса; интерфейс Gradio и REST API. | MIT (код); официальные модели Ace-Step1.5 и XL Turbo помечены MIT на Hugging Face; выбранные веса фиксируются отдельно |
| [Audio Separator](https://github.com/nomadkaraoke/python-audio-separator) | Разделение готовой аудиозаписи на голос, инструментал и другие дорожки; CLI/Python API для пакетной обработки и подготовки музыкальных материалов. | MIT (код); условия выбранных весов проверяются отдельно |
| [Stem Studio](https://github.com/wassermanproductions/stem-studio) | Делит готовый микс на три дорожки — диалоги, музыка, эффекты — с точным совпадением по сэмплам; для видео может собрать MOV с тремя дорожками | Apache-2.0 (репозиторий); код модели TIGER — MIT, веса TIGER-DnR — Apache-2.0; ffmpeg в сборке для Windows под GPL |
| [Ultimate Music Studio](https://github.com/timoncool/YuE2-Studio) | Делает песню с голосом по описанию стиля и вашему тексту, до десяти минут. Ноты можно поправить и спеть заново. Умеет каверы, продолжение записи, разделение на шесть дорожек, MIDI и выгрузку в WAV, FLAC и MP3 | MIT (код студии). Веса моделей — отдельно: YuE2 — CC BY-NC 4.0 с разрешением частным авторам продавать свои песни, компаниям нужна лицензия авторов; у остальных моделей и голосов свои условия. В составе есть AGPL-3.0 (audioMotion-analyzer) и GPL-2.0 (звуки A320U) |
| [ACE Music V1 Flash](https://github.com/ACE-Music/ACE-Music-V1-Flash) | Пишет песню целиком по описанию и словам, делит готовую на инструменты | Apache-2.0 |

### Разработка и анализ кода

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Repomix](https://github.com/yamadashy/repomix) | Собирает выбранный код в компактный XML/Markdown/JSON, считает токены, учитывает ignore-файлы и проверяет известные форматы секретов; MCP позволяет читать и искать полученный контекст. | MIT |
| [Semgrep CE / MCP](https://github.com/semgrep/semgrep) | Детерминированный поиск потенциальных ошибок и уязвимостей по правилам для разных языков; встроенный MCP позволяет запускать проверки из агента. | LGPL-2.1-or-later для Semgrep CE; Pro/AppSec Platform и правила имеют отдельные условия |
| [Ruff](https://github.com/astral-sh/ruff) | Локальный линтер и форматтер Python, включая сортировку импортов и диагностику распространённых ошибок; обычный инструмент работает без ИИ. | MIT |
| [ast-grep](https://github.com/ast-grep/ast-grep) | Ищет код по синтаксическому дереву, строит структурные обзоры и выполняет контролируемые массовые преобразования; полезен для миграций API и собственных правил. | MIT |
| [ILSpy](https://github.com/icsharpcode/ILSpy) | Декомпилятор .NET: посмотреть, что на самом деле попало в собственные сборки Unity и плагины | MIT |

### CAD и инженерия

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [FreeCAD MCP](https://github.com/neka-nat/freecad-mcp) | Управление FreeCAD через MCP: создание и изменение моделей, просмотр документов и снимков, запуск Python и задач FEM. | MIT |
| [CadQuery](https://github.com/CadQuery/cadquery) | Параметрические CAD-модели и сборки из Python-скриптов; экспорт STEP, DXF, STL и 3MF, повторяемое построение без обязательного ИИ. | Apache-2.0; зависимости OCCT/OCP имеют собственные лицензии |
| [SolidCraft](https://github.com/tangency-labs/solidcraft) | Точная модель детали, которая перестраивается при смене размера: эскизы, тела, листовой металл, сборки и чертежи. Читает и пишет STEP, STL, 3MF и DXF | MIT или Apache-2.0 на выбор (код); название, логотип и значки — под отдельной лицензией |
| [Sculta](https://github.com/wrong-nebula/sculta) | Агент описывает деталь несколькими строками и получает проверенную модель, её картинку и файл для печати или CAD. Blender и видеокарта не нужны | MIT |

### Документация и диаграммы

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Mermaid CLI](https://github.com/mermaid-js/mermaid-cli) | Рендерит текстовые диаграммы Mermaid и блоки в Markdown в SVG, PNG и PDF для документации, отчётов и автоматической сборки | MIT |
| [draw.io MCP](https://github.com/jgraph/drawio-mcp) | Создаёт редактируемые диаграммы draw.io из XML, Mermaid и CSV, ищет фигуры и читает или изменяет отдельные страницы локального файла | Apache-2.0 (сервер); libavoid — LGPL-2.1 |
| [Anatomy](https://github.com/wheresryan22/anatomy) | Объясняет сложное устройство живой картинкой: механизм в разрезе, который можно крутить и запускать | MIT |

### Поиск и понимание проекта

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [QMD](https://github.com/tobi/qmd) | Ищет по локальным документам по словам или смыслу, объединяет BM25, эмбеддинги и reranking; отдаёт результаты через CLI и MCP | MIT; локальные модели имеют собственные лицензии |
| [Graphify](https://github.com/Graphify-Labs/graphify) | Строит граф структуры кода через AST, показывает связи символов и помогает находить контекст и область влияния изменений | Apache-2.0; прежние MIT-части и NOTICE сохранены |
| [Funes: память агентов](https://github.com/huggingface/funes) | Агент сам находит, что и почему решили в прошлых разговорах. Память одна на Claude Code, Codex и других агентов компьютера, у каждой находки видно, из какого она разговора | Apache-2.0 |

### Разработка и проверка интерфейсов

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp) | Агент записывает профили производительности Chrome, исследует сетевые запросы, ошибки консоли, память и доступность страницы; дополняет обычную браузерную автоматизацию диагностикой DevTools. | Apache-2.0 |
| [Vercel React Skills](https://github.com/vercel-labs/agent-skills) | Правила производительности React/Next.js и проектирования составных компонентов: сетевые цепочки, размер сборки, перерисовки и поддерживаемые API компонентов. | MIT (указано в SKILL.md выбранных двух папок и README) |
| [axe-core](https://github.com/dequelabs/axe-core) | Автоматически проверяет доступность HTML-интерфейса: ARIA, подписи элементов, структуру и другие правила; дополняет функциональные браузерные тесты. | MPL-2.0; включённые зависимости имеют отдельные лицензии |

### Тестирование API и нагрузки

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Grafana k6](https://github.com/grafana/k6) | Создаёт заданную нагрузку на HTTP, WebSocket и gRPC API, измеряет задержки и ошибки, проверяет пороговые условия производительности. | AGPL-3.0 |
| [Schemathesis](https://github.com/schemathesis/schemathesis) | Генерирует граничные и некорректные запросы из OpenAPI или GraphQL, проверяет ответы и последовательности операций, помогает воспроизводить ошибки API. | MIT |
| [Bruno](https://github.com/usebruno/bruno) | Настольный клиент для составления и проверки API-запросов; коллекции хранятся обычными файлами и запускаются также через CLI в автоматических проверках. | MIT (открытый код); платные редакции и возможности имеют отдельные условия |

### Проверка безопасности и поставки

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Gitleaks](https://github.com/gitleaks/gitleaks) | Ищет похожие на пароли, API-ключи и токены значения в файлах, stdin и истории Git; поддерживает baseline и машиночитаемые отчёты. | MIT |
| [Trivy](https://github.com/aquasecurity/trivy) | Проверяет зависимости, контейнерные образы и инфраструктурные конфигурации, находит известные уязвимости и строит перечень компонентов поставки — SBOM. | Apache-2.0; условия источников баз и сторонних компонентов отдельные |

### Электроника и производство

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [KiCad CLI](https://github.com/KiCad/kicad-source-mirror) | Проверяет электрические схемы и платы через ERC/DRC, выгружает Gerber, сверловку, BOM, чертежи и 3D-модели для повторяемой подготовки производства | GPL-3.0-or-later (основной код); сторонние компоненты и библиотеки имеют отдельные условия |
| [PixelArtistry: картинка в модель для 3D-печати](https://github.com/pixelartistry/PixelArtistry-Image-to-3D-Print) | Пять готовых графов ComfyUI и установщик для Windows: из одной картинки получается водонепроницаемая 3D-модель (STL) для печати, с вариантами 1K, 1536, 2K и по нескольким видам | MIT (GitHub показывает NOASSERTION из-за строки об авторских правах Comfy Org в файле LICENSE); модели Pixal3D, TRELLIS.2, Qwen-Image — свои условия |

### Графика и векторные изображения

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [VTracer](https://github.com/visioncortex/vtracer) | Преобразует цветные или чёрно-белые растровые изображения в SVG, трассирует области и кривые, убирает мелкие пятна и регулирует детализацию контуров | MIT (LICENSE); Cargo-манифест CLI допускает MIT OR Apache-2.0 |

### Дизайн интерфейса

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Penpot MCP](https://github.com/penpot/penpot) | Читает и изменяет компоненты, слои, стили и дизайн-токены Penpot; связывает макет и код, экспортирует элементы интерфейса | MPL-2.0 |

### Документы и публикация

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [Pandoc](https://github.com/jgm/pandoc) | Собирает Markdown и другие текстовые форматы в DOCX, HTML, EPUB, PDF и презентации с шаблонами, формулами, ссылками и библиографией | GPL-2.0-or-later |

### Запись и демонстрация

| Что | Что даёт | Лицензия |
| --- | --- | --- |
| [OBS WebSocket](https://github.com/obsproject/obs-websocket) | Управляет сценами, записью, источниками и снимками OBS Studio через API для демонстраций, протоколирования и повторяемого захвата | GPL-2.0-or-later |
