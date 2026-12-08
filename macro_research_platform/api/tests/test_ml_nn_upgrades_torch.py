"""PyTorch-isolated tests for Stages 1–4 ML/NN upgrades:
- MacroTFT v3: RevIN, ExponentialMIDASEncoder, InvertedDomainAttention (iTransformer),
  FiLMModulator, MonotonicQuantileHead, Portfolio Head, and batched padded node_mask
- MacroTFTDeepEnsemble (multi-seed epistemic std)
- ModularSequence with RevIN enabled
- DifferentiablePortfolioLoss, DifferentiableRankICLoss, FactorNeutralizationLayer, PinballQuantileLoss
- Online EWC (`EWCDRLoss.update_online`) and `collate_padded_experiences`
"""
from __future__ import annotations

from types import SimpleNamespace
import torch
import pytest


def test_macro_tft_v3_all_blocks_and_batched_graph_padding():
    from api.ml.institutional.model import MacroTFT, MacroTFTDeepEnsemble, ModelConfig

    cfg = ModelConfig(
        domains=4, domain_inputs=8, graph_inputs=10, known_future_inputs=4,
        tasks=3, hidden=32, heads=4, top_k=2, horizons=(1, 3, 6),
        architecture_version=3, hf_features=6, quantiles=(0.10, 0.50, 0.90),
        portfolio_assets=5, max_gross_leverage=1.5,
    )
    model = MacroTFT(cfg)
    b, t, n_nodes = 4, 12, 6
    specialists = torch.randn(b, t, cfg.domains, cfg.domain_inputs)
    graph_nodes = torch.randn(b, n_nodes, cfg.graph_inputs)
    edge_index = torch.tensor([[0, 1, 2], [1, 2, 3]], dtype=torch.long)
    known_future = torch.randn(b, max(cfg.horizons), cfg.known_future_inputs)
    hf_stream = torch.randn(b, 20, cfg.hf_features)
    node_mask = torch.tensor([
        [1, 1, 1, 1, 0, 0],
        [1, 1, 1, 1, 1, 1],
        [1, 1, 1, 0, 0, 0],
        [1, 1, 1, 1, 1, 0],
    ], dtype=torch.bool)

    out = model(
        specialists, graph_nodes, edge_index, known_future,
        hf_stream=hf_stream, node_mask=node_mask,
    )
    assert out['predictions'].shape == (b, len(cfg.horizons), cfg.tasks)
    assert out['quantiles'].shape == (b, len(cfg.horizons), cfg.tasks, 3)
    # Non-crossing quantile invariant: q10 <= q50 <= q90 everywhere
    q = out['quantiles']
    assert (q[..., 1:] >= q[..., :-1] - 1e-6).all()
    # Portfolio head respects gross leverage cap
    pw = out['portfolio_weights']
    assert pw.shape == (b, 5)
    assert (pw.abs().sum(dim=-1) <= cfg.max_gross_leverage + 1e-5).all()

    # Backprop check through all v3 blocks simultaneously
    loss = out['predictions'].square().mean() + q.square().mean() + pw.square().mean()
    loss.backward()
    assert model.midas.theta1.grad is not None and torch.isfinite(model.midas.theta1.grad).all()
    assert model.revin.gamma.grad is not None and torch.isfinite(model.revin.gamma.grad).all()

    # Multi-seed Deep Ensemble returns epistemic std > 0
    ens = MacroTFTDeepEnsemble(cfg, seeds=(11, 22, 33))
    eout = ens(specialists[:2], graph_nodes[:2], edge_index, known_future[:2], hf_stream=hf_stream[:2])
    assert eout['probabilities'].shape == (2, len(cfg.horizons), cfg.tasks)
    assert float(eout['epistemic_std'].mean()) > 0.0


def test_differentiable_portfolio_rank_ic_neutralization_and_pinball_losses():
    from api.ml.institutional.losses import (
        DifferentiablePortfolioLoss,
        DifferentiableRankICLoss,
        FactorNeutralizationLayer,
        PinballQuantileLoss,
    )

    # 1. DifferentiablePortfolioLoss decreases as weights align with positive returns
    torch.manual_seed(7)
    rets = torch.randn(3, 40, 4) * 0.01
    rets[..., 0] += 0.004  # asset 0 has positive drift
    w_param = torch.zeros(3, 40, 4, requires_grad=True)
    opt = torch.optim.Adam([w_param], lr=0.1)
    crit = DifferentiablePortfolioLoss(transaction_cost=0.0005, impact_cost=0.0002, turnover_penalty=0.01, cvar_weight=0.1)
    loss0 = float(crit(torch.tanh(w_param), rets).detach())
    for _ in range(15):
        opt.zero_grad()
        l = crit(torch.tanh(w_param), rets)
        l.backward()
        opt.step()
    loss1 = float(crit(torch.tanh(w_param), rets).detach())
    assert loss1 < loss0

    # 2. FactorNeutralizationLayer strips factor beta exposure to ~0
    neut = FactorNeutralizationLayer(ridge=1e-6)
    exposures = torch.randn(2, 20, 3)
    raw_scores = (exposures @ torch.tensor([1.5, -0.8, 0.4])).detach() + 0.1 * torch.randn(2, 20)
    z_clean = neut(raw_scores, exposures)
    corr_after = torch.bmm(exposures.transpose(-1, -2), z_clean.unsqueeze(-1)).abs().max()
    assert float(corr_after) < 1e-3

    # 3. DifferentiableRankICLoss reaches ~ -1.0 for perfectly aligned cross-sectional signals
    ric = DifferentiableRankICLoss()
    y = torch.randn(4, 15)
    assert float(ric(y * 2.0 + 1.0, y)) == pytest.approx(-1.0, abs=1e-4)
    assert float(ric(-y, y)) == pytest.approx(1.0, abs=1e-4)

    # 4. PinballQuantileLoss penalizes crossed quantiles strictly more than sorted ones
    pin = PinballQuantileLoss((0.1, 0.5, 0.9), crossing_penalty=2.0)
    tgt = torch.zeros(2, 4)
    ordered = torch.tensor([[[-1.0, 0.0, 1.0]] * 4] * 2)
    crossed = torch.tensor([[[1.0, 0.0, -1.0]] * 4] * 2)
    assert float(pin(crossed, tgt)) > float(pin(ordered, tgt))


def test_modular_sequence_with_revin_and_online_ewc_and_padded_collation():
    from api.ml.modular import make_network
    from api.ml.institutional.model import ModelConfig
    from api.ml.institutional.training import TrainableMacroSystem, collate_padded_experiences
    from api.ml.institutional.continual import Experience
    from api.ml.institutional.advanced_continual import EWCDRLoss

    # 1. ModularSequence with use_revin=True runs cleanly
    cfg = SimpleNamespace(hidden=32, layers=1, dropout=0.1, attention_heads=4, wide=True, use_revin=True)
    net = make_network(12, 3, cfg, groups={'rates': [0, 1, 2, 3], 'macro': [4, 5, 6, 7], 'mkt': [8, 9, 10, 11]})
    x = torch.randn(2, 24, 12) * 5.0 + 100.0
    out = net(x)
    assert out.shape == (2, 3) and torch.isfinite(out).all()

    # 2. Padded collation + Online EWC update
    mcfg = ModelConfig(domains=3, domain_inputs=4, graph_inputs=6, known_future_inputs=2, tasks=2, hidden=16, heads=2, top_k=1, horizons=(1, 3))
    sys_m = TrainableMacroSystem(mcfg, ('binary', 'binary'))

    def _ex(eid: str, n_nodes: int) -> Experience:
        return Experience(
            id=eid, origin='2026-01-01T00:00:00Z', label_known_at='2026-04-01T00:00:00Z',
            feature_schema='s1', stratum='normal',
            tensors={
                'specialists': torch.randn(1, 6, 3, 4),
                'graph_nodes': torch.randn(1, n_nodes, 6),
                'edge_index': torch.tensor([[0], [1]], dtype=torch.long),
                'known_future': torch.randn(1, 3, 2),
                'target': torch.randint(0, 2, (1, 2, 2)).float(),
                'known': torch.ones(1, 2, 2, dtype=torch.bool),
            },
        )

    ex1, ex2 = _ex('e1', 3), _ex('e2', 5)
    batch = collate_padded_experiences([ex1, ex2])
    assert batch['graph_nodes'].shape == (2, 5, 6)
    assert batch['node_mask'].shape == (2, 5)
    assert int(batch['node_mask'][0].sum()) == 3 and int(batch['node_mask'][1].sum()) == 5
    bloss = sys_m.loss(batch)
    assert torch.isfinite(bloss)

    ewc0 = EWCDRLoss.estimate(sys_m, [ex1])
    ewc1 = ewc0.update_online(sys_m, [ex2], decay=0.85)
    assert any(float(ewc1.fisher[k].sum()) > 0 for k in ewc1.fisher)
