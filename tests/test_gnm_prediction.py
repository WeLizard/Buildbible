"""Verify GNM track validation and, with local assets, the real LiteRT Mapper."""
import os
from pathlib import Path

import pytest

from buildbible.extensions.motion_studio import gnm_prediction as gnm


class KnownWeights:
    channels = ("eyes_closed_l", "eyes_look_down_l", "tongue_out")

    def weights(self, expression):
        return [.25, 0, .6]


def track():
    return {
        "schema": "gnm-expression/1", "basis": "gnm-v4.0-head",
        "frames": [
            {"frame": 4, "time": .2, "expression": [0.0] * 383, "confidence": .8},
            {"frame": 7, "time": .35, "expression": [.25] * 383},
        ],
    }


def test_maps_percent_preserves_time_and_does_not_export_fake_gaze():
    exported = gnm.export_track(track(), KnownWeights(), {"eyes_closed_l": "Blink.L"})
    assert exported["schema"] == "unity-face/1"
    assert exported["source"] == "google-gnm-expression-mapper"
    assert exported["units"] == "percent"
    assert exported["targetNames"] == "unity-rig"
    assert exported["unmappedChannels"] == ["tongue_out"]
    assert exported["maskedChannels"] == ["eyes_look_down_l"]
    assert exported["frames"] == [
        {"frame": 4, "time": .2, "confidence": .8, "blendshapes": {"Blink.L": 25},
         "openxr": {"eyes_closed_l": 25, "eyes_look_down_l": 0, "tongue_out": 60}},
        {"frame": 7, "time": .35, "blendshapes": {"Blink.L": 25},
         "openxr": {"eyes_closed_l": 25, "eyes_look_down_l": 0, "tongue_out": 60}},
    ]


@pytest.mark.parametrize("targets", [
    {"eyeBlinkLeft": "Blink.L"}, {"eyes_look_down_l": "LookDown"}, {"tongue_out": " "},
    {"eyes_closed_l": "Face", "tongue_out": "Face"},
])
def test_bad_rig_mapping_cannot_apply(targets):
    with pytest.raises(ValueError):
        gnm.export_track(track(), KnownWeights(), targets)


def test_explicit_identity_mapping_names_real_rig_channels():
    bundle = gnm.export_track(track(), KnownWeights(), {"eyes_closed_l": "eyes_closed_l"})
    assert bundle["targetNames"] == "unity-rig"
    assert bundle["frames"][0]["blendshapes"] == {"eyes_closed_l": 25}


def test_native_output_has_no_fabricated_rig_mapping():
    bundle = gnm.export_track(track(), KnownWeights())
    assert bundle["targetNames"] == "openxr"
    assert bundle["frames"][0]["blendshapes"] == {"eyes_closed_l": 25, "tongue_out": 60}


@pytest.mark.parametrize("key,value", [("frame", 4), ("time", .2), ("time", float("nan")), ("confidence", True)])
def test_bad_timeline(key, value):
    document = track()
    document["frames"][1][key] = value
    with pytest.raises(ValueError):
        gnm.export_track(document, KnownWeights())


def test_rejects_other_basis_even_if_input_has_383_values():
    document = dict(track(), basis="arkit52")
    with pytest.raises(ValueError, match="gnm-v4.0-head"):
        gnm.export_track(document, KnownWeights())


def test_does_not_use_unknown_metadata(tmp_path):
    (tmp_path / "metadata.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="metadata.json"):
        gnm.ExpressionMapper(tmp_path / "model.tflite")


@pytest.mark.requires_local_data
@pytest.mark.skipif(not os.environ.get("BB_GNM_MAPPER_MODEL"), reason="requires the local official GNM Mapper")
def test_real_model_with_two_test_vectors():
    mapper = gnm.ExpressionMapper(Path(os.environ["BB_GNM_MAPPER_MODEL"]))
    assert len(mapper.channels) == 68
    assert mapper.channels[12] == "eyes_closed_l"
    assert mapper.channels[63] == "tongue_out"
    output = gnm.export_track(track(), mapper)
    first, second = output["frames"]
    assert len(first["openxr"]) == 68
    assert len(first["blendshapes"]) == 60
    assert first["openxr"] != second["openxr"]
    assert all(0 <= weight <= 100 for weight in second["openxr"].values())
    assert all(second["openxr"][key] == 0 for key in output["maskedChannels"])
    with pytest.raises(ValueError, match="383"):
        mapper.weights([0.0] * 52)
    with pytest.raises(ValueError, match="float32"):
        mapper.weights([0.0] * 382 + [float("nan")])
