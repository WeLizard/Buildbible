"""Example trusted extension for BuildBible Jobs."""
from pydantic import BaseModel, ConfigDict

from buildbible.onboarding.jobs import Operation


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    count_blank_lines: bool = True


def run(inputs, params, out):
    from bb_text_stats_run import run as count
    return count(inputs, params, out)


def operation():
    return Operation("local.text-stats", "Статистика текста", ["document"], Params, run,
                     ["report"], derives=True, version=1)
