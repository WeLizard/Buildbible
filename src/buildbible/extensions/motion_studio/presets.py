"""Default animation pack presets and prompt templates for Motion Studio."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List

PRESETS: Dict[str, Dict[str, Any]] = {
    "locomotion": {
        "id": "locomotion",
        "title": "Базовое передвижение",
        "slots": [
            {
                "id": "idle",
                "title": "Покой (Idle)",
                "prompt": (
                    "A person stands calmly in place with relaxed shoulders, "
                    "breathing gently and subtly shifting weight from one foot to the other."
                ),
                "duration": 4.0,
            },
            {
                "id": "walk",
                "title": "Шаг (Walk)",
                "prompt": (
                    "A person walks forward at a steady natural pace with balanced posture "
                    "and relaxed alternating arm swing."
                ),
                "duration": 4.0,
            },
            {
                "id": "run",
                "title": "Бег (Run)",
                "prompt": (
                    "A person runs forward at a steady athletic pace with bent elbows, "
                    "leaned slightly forward and strong stride."
                ),
                "duration": 3.5,
            },
            {
                "id": "jump",
                "title": "Прыжок (Jump)",
                "prompt": (
                    "A person bends both knees, jumps vertically into the air with arms swinging up, "
                    "and lands stably back on both feet."
                ),
                "duration": 3.0,
            },
            {
                "id": "turn_left_90",
                "title": "Поворот налево 90°",
                "prompt": (
                    "A person steps cleanly to turn 90 degrees to the left in place "
                    "and settles into a balanced standing pose."
                ),
                "duration": 3.0,
            },
            {
                "id": "turn_right_90",
                "title": "Поворот направо 90°",
                "prompt": (
                    "A person steps cleanly to turn 90 degrees to the right in place "
                    "and settles into a balanced standing pose."
                ),
                "duration": 3.0,
            },
        ],
    },
    "combat": {
        "id": "combat",
        "title": "Боевой и экшен",
        "slots": [
            {
                "id": "idle_combat",
                "title": "Боевая стойка",
                "prompt": (
                    "A person holds an alert combat stance with knees slightly bent, "
                    "weight centered and fists raised in guard."
                ),
                "duration": 4.0,
            },
            {
                "id": "attack_light",
                "title": "Лёгкая атака",
                "prompt": (
                    "From a guard stance, a person steps forward slightly and throws a crisp "
                    "light right-hand punch, then recoils back to guard."
                ),
                "duration": 3.0,
            },
            {
                "id": "dodge_roll",
                "title": "Уклонение / Перекат",
                "prompt": (
                    "A person drops low into an agile forward dodge roll across the ground "
                    "and rises cleanly back onto their feet."
                ),
                "duration": 3.5,
            },
            {
                "id": "hit_react",
                "title": "Реакция на удар",
                "prompt": (
                    "A person recoils backward from a sudden impact to the upper body, "
                    "steps back once and quickly regains balance."
                ),
                "duration": 3.0,
            },
            {
                "id": "victory",
                "title": "Победный жест",
                "prompt": (
                    "A person raises both arms overhead in a celebratory triumphant gesture "
                    "and lowers them back into a confident stance."
                ),
                "duration": 4.0,
            },
        ],
    },
    "custom": {
        "id": "custom",
        "title": "Пустой / Свой набор",
        "slots": [],
    },
}


def list_presets() -> List[Dict[str, Any]]:
    """Return a JSON-safe list of all motion pack presets."""
    return [deepcopy(PRESETS[key]) for key in ("locomotion", "combat", "custom")]
