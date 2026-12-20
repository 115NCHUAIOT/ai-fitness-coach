import sys
import types
from unittest.mock import Mock

import numpy as np
import pytest
import torch

from VAD import vad_handler


def test_model_path_override_and_missing(monkeypatch, tmp_path):
    model = tmp_path / "model.onnx"
    monkeypatch.setenv("SILERO_VAD_MODEL_PATH", str(model))
    with pytest.raises(FileNotFoundError, match="model.onnx"):
        vad_handler._offline_model_path()
    model.touch()
    assert vad_handler._offline_model_path() == model


def test_model_path_from_faster_whisper(monkeypatch, tmp_path):
    monkeypatch.delenv("SILERO_VAD_MODEL_PATH", raising=False)
    model = tmp_path / "silero_vad_v6.onnx"
    model.touch()
    package = types.ModuleType("faster_whisper")
    package.__path__ = []
    utils = types.ModuleType("faster_whisper.utils")
    setattr(utils, "get_assets_path", lambda: str(tmp_path))
    monkeypatch.setitem(sys.modules, "faster_whisper", package)
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", utils)
    assert vad_handler._offline_model_path() == model


def test_streaming_state_context_and_reset(monkeypatch, tmp_path):
    calls = []

    class Session:
        def __init__(self, path, providers):
            assert providers == ["CPUExecutionProvider"]

        def run(self, outputs, inputs):
            calls.append({k: v.copy() for k, v in inputs.items()})
            return [
                np.array([[0.75]], dtype=np.float32),
                inputs["h"] + 1,
                inputs["c"] + 2,
            ]

    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(InferenceSession=Session))
    model = vad_handler.SileroOnnxStreamingModel(tmp_path / "model.onnx")
    frame = torch.arange(512, dtype=torch.float32)
    assert model(frame, 16000).item() == 0.75
    model(frame, 16000)
    assert calls[0]["input"].shape == (1, 576)
    assert np.all(calls[0]["input"][0, :64] == 0)
    np.testing.assert_array_equal(calls[1]["input"][0, :64], np.arange(448, 512))
    assert calls[1]["h"].shape == (1, 1, 128)
    assert np.all(calls[1]["h"] == 1)
    assert np.all(calls[1]["c"] == 2)
    assert np.all(calls[0]["h"] == 0)
    assert np.all(calls[0]["c"] == 0)
    model.reset_states()
    model(frame, 16000)
    assert np.all(calls[-1]["h"] == 0)
    assert np.all(calls[-1]["c"] == 0)
    with pytest.raises(ValueError, match="requires 16000 Hz"):
        model(torch.zeros(512), 8000)
    with pytest.raises(ValueError, match="512 mono samples"):
        model(torch.zeros(256), 16000)


def test_offline_setup_avoids_hub_and_reframes(monkeypatch, tmp_path):
    model_path = tmp_path / "model.onnx"
    model_path.touch()
    monkeypatch.setenv("S2S_OFFLINE", "1")
    monkeypatch.setenv("SILERO_VAD_MODEL_PATH", str(model_path))
    hub = Mock(side_effect=AssertionError("hub must not be called"))
    monkeypatch.setattr(torch.hub, "load", hub)
    model = Mock()
    monkeypatch.setattr(vad_handler, "SileroOnnxStreamingModel", lambda path: model)
    handler = vad_handler.VADHandler.__new__(vad_handler.VADHandler)
    listening = Mock()
    listening.is_set.return_value = True
    handler.setup(listening)
    handler._process_chunk = Mock(return_value=iter(()))
    list(handler.process(b"a" * 400))
    list(handler.process(b"b" * 1648))
    assert [call.args[0] for call in handler._process_chunk.call_args_list] == [
        b"a" * 400 + b"b" * 624, b"b" * 1024
    ]
    hub.assert_not_called()
    handler.on_session_end()
    assert handler._offline_audio == b""
