"""Deep-network upgrade (docs/neural_network_upgrade_2026-12.md): compact profile, wide path, input noise, occlusion
effects in the measured trace, and the evidence summary shown beside the live view."""
import os

import numpy as np
import pytest

if os.environ.get("MACRO_TEST_TORCH") != "1":     # torch group only (`make test-torch`): see the Makefile note on OpenMP
    pytest.skip("torch tests run in their own process", allow_module_level=True)
torch = pytest.importorskip("torch")

from api.ml import deep, deep_config, deep_evidence  # noqa: E402
from api.ml.modular import make_network  # noqa: E402


def test_existing_profiles_keep_their_fingerprints():
    # fold caches and live-record cohorts are keyed by these; adding optional fields must not change them
    assert deep_config.fingerprint(deep_config.PROFILES["expanded"]) == "63660395c106"
    assert deep_config.fingerprint(deep_config.PROFILES["reference"]) == "b06e78bdcae1"
    assert deep_config.fingerprint(deep_config.PROFILES["research_xl"]) == "ab0fccfdf72e"
    compact = deep_config.PROFILES["compact"]
    assert not compact.wide and compact.input_noise == 0.1 and compact.hidden == 16 and compact.layers == 1
    assert deep_config.fingerprint(compact) not in {"63660395c106", "b06e78bdcae1", "ab0fccfdf72e"}


def test_validation_rejects_bad_new_fields():
    from dataclasses import replace
    with pytest.raises(ValueError):
        deep_config.validate(replace(deep_config.PROFILES["compact"], input_noise=2.0))
    with pytest.raises(ValueError):
        deep_config.validate(replace(deep_config.PROFILES["compact"], wide=1))


def test_wide_path_adds_a_linear_read_of_the_latest_month():
    torch.manual_seed(0)
    from dataclasses import replace
    net = make_network(6, 2, replace(deep_config.PROFILES["compact"], wide=True), {"a": [0, 1, 2], "b": [3, 4, 5]})
    net.eval()
    assert net.wide is not None
    x = torch.randn(3, 24, 6)
    with torch.no_grad():
        full = net(x)
        fused, _ = net.encode(x)
        h, _ = net.gru(fused)
        deep_only = torch.cat([head(net.norm(h[:, -1])) for head in net.heads], dim=1)
        assert torch.allclose(full, deep_only + net.wide(x[:, -1]), atol=1e-6)
    assert make_network(6, 2, deep_config.PROFILES["expanded"]).wide is None


def test_trace_occlusion_effects_match_manual_occlusion():
    torch.manual_seed(1)
    net = make_network(6, 2, deep_config.PROFILES["expanded"], {"a": [0, 1, 2], "b": [3, 4, 5]})
    net.eval()
    x = torch.randn(1, 24, 6)
    tr = net.trace(x)
    e = np.array(tr["module_effects"])
    assert e.shape == (24, 2, 2)
    blank = x.clone()
    blank[:, :, 3:6] = 0.0
    with torch.no_grad():
        expected = (torch.sigmoid(net(x)) - torch.sigmoid(net(blank)))[0].numpy()
    assert np.allclose(e[-1, 1], expected, atol=1e-4)
    assert np.allclose(tr["probabilities"][-1], torch.sigmoid(net(x))[0].detach().numpy(), atol=1e-5)


def test_noisy_training_with_wide_path_trains_and_predicts():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(160, 24, 4)).astype(np.float32)
    signal = X[:, -1, 0] + 0.3 * rng.normal(size=160)
    Y = np.stack([(signal > 0).astype(np.float32), (rng.random(160) > 0.5).astype(np.float32)], axis=1)
    from dataclasses import replace
    cfg = replace(deep_config.PROFILES["compact"], epochs=40, seed_budget_seconds=30, wide=True)
    net = deep._train(X, Y, 0, cfg, groups={"a": [0, 1], "b": [2, 3]})
    p = deep._predict([net], X[-30:])
    assert p.shape == (30, 2) and np.all((p >= 0) & (p <= 1))
    # with the wide path on, it finds the linear signal in the first task
    assert np.corrcoef(p[:, 0], X[-30:, -1, 0])[0, 1] > 0.5


def test_evidence_summary_ranks_the_deep_model():
    models = {"deep_sequence": {"record": {"skill_vs_base_rate": 0.077, "auroc": 0.59, "brier": 0.148}},
              "average": {"record": {"skill_vs_base_rate": 0.276, "auroc": 0.84}, "name": "Average"},
              "network": {"record": {"skill_vs_base_rate": 0.117, "auroc": 0.7}},
              "regime_switch": {"record": {"skill_vs_base_rate": None}}}
    s = deep_evidence.summarize(models, {"average": "Average of all models"})
    assert s["rank"] == 3 and s["of"] == 3
    assert s["best"] == {"model": "average", "name": "Average of all models", "skill": 0.276, "auc": 0.84}
    assert deep_evidence.summarize({"average": models["average"]}) is None
