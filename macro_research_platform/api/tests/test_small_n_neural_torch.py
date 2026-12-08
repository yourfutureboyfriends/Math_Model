"""
PyTorch Unit Tests for Small-N Neural Macro Baselines (`DLinearMacroForecaster` & `PatchTSTMacroForecaster`).

Run in an isolated torch process:
  MACRO_TEST_TORCH=1 .venv/bin/python -m pytest api/tests/test_small_n_neural_torch.py -q
"""
from __future__ import annotations

import os
import pytest

if os.environ.get("MACRO_TEST_TORCH") != "1":
    pytest.skip("Isolated torch test suite (set MACRO_TEST_TORCH=1)", allow_module_level=True)

import torch

from api.ml.institutional.small_n_models import (
    DLinearMacroForecaster,
    PatchTSTMacroForecaster,
    parameter_count,
)


def test_dlinear_macro_forecaster_forward_monotonic_and_training():
    torch.manual_seed(7)
    model = DLinearMacroForecaster(seq_len=24, n_features=8, horizon=6, n_quantiles=5)
    assert parameter_count(model) < 50_000  # strictly small-N parameter budget

    x = torch.randn(16, 24, 8)
    y_target = x[:, -6:, 0] * 0.5
    out = model(x)
    assert out["point"].shape == (16, 6)
    assert out["quantiles"].shape == (16, 6, 5)
    assert out["prob_logit"].shape == (16, 1)
    # Strict non-crossing across quantiles
    q = out["quantiles"]
    assert torch.all(q[:, :, 1:] >= q[:, :, :-1] - 1e-6)

    # Verify gradient flow reduces MSE loss cleanly
    opt = torch.optim.Adam(model.parameters(), lr=2e-2)
    loss0 = float(torch.nn.functional.mse_loss(model(x)["point"], y_target))
    for _ in range(12):
        opt.zero_grad()
        loss = torch.nn.functional.mse_loss(model(x)["point"], y_target)
        loss.backward()
        opt.step()
    loss1 = float(torch.nn.functional.mse_loss(model(x)["point"], y_target))
    assert loss1 < loss0


def test_patchtst_macro_forecaster_forward_monotonic_and_training():
    torch.manual_seed(13)
    model = PatchTSTMacroForecaster(
        seq_len=24, n_features=6, horizon=4, n_quantiles=5, patch_len=4, stride=2, d_model=24, n_heads=4, n_layers=2
    )
    assert parameter_count(model) < 120_000  # lightweight channel-independent architecture

    x = torch.randn(12, 24, 6)
    y_target = x[:, -4:, 0] * 0.4
    out = model(x)
    assert out["point"].shape == (12, 4)
    assert out["quantiles"].shape == (12, 4, 5)
    assert out["prob_logit"].shape == (12, 1)
    q = out["quantiles"]
    assert torch.all(q[:, :, 1:] >= q[:, :, :-1] - 1e-6)

    opt = torch.optim.Adam(model.parameters(), lr=1e-2)
    loss0 = float(torch.nn.functional.mse_loss(model(x)["point"], y_target))
    for _ in range(10):
        opt.zero_grad()
        loss = torch.nn.functional.mse_loss(model(x)["point"], y_target)
        loss.backward()
        opt.step()
    loss1 = float(torch.nn.functional.mse_loss(model(x)["point"], y_target))
    assert loss1 < loss0
