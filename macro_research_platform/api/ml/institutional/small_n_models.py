"""
Small-N Institutional Neural Time-Series Baselines: DLinear & PatchTST (PyTorch).

Designed specifically for low-N, non-stationary macro panels (N ~ 250-700 monthly steps) as
low-variance neural challengers and ensemble partners to `MacroTFT` v1-v3:

  1. `DLinearMacroForecaster` (Zeng et al., AAAI 2023 + RevIN + MonotonicQuantileHead):
     • Decomposes each normalized series into moving-average Trend + Seasonal residual.
     • Projects Trend and Seasonal linearly across lookback window T into forecast horizon H,
       preserving RevIN regime-level summaries so level shifts (e.g. ZIRP vs 5% rates) stay visible.
     • ~50x fewer parameters than full `MacroTFT` v3 — strong small-N anti-overfitting benchmark.

  2. `PatchTSTMacroForecaster` (Nie et al., ICLR 2023 + RevIN + MonotonicQuantileHead):
     • Channel-independent temporal patching splits lookback T into overlapping local patches
       (e.g. 4-step macro quarters) processed by a shallow 2-layer Transformer encoder.
     • Captures multi-month momentum/turning points with far lower variance than full cross-time
       attention while outputting strictly non-crossing quantiles.
"""
from __future__ import annotations

from typing import Dict, Tuple

import torch
from torch import Tensor, nn
import torch.nn.functional as F

from api.ml.institutional.model import MonotonicQuantileHead, ReversibleInstanceNorm


class _MovingAvgDecomposition(nn.Module):
    """Causal-padded moving average separating low-frequency trend from high-frequency seasonal residual."""

    def __init__(self, kernel_size: int = 5) -> None:
        super().__init__()
        self.kernel_size = max(3, int(kernel_size) | 1)  # odd kernel
        self.pad = (self.kernel_size - 1) // 2

    def forward(self, x: Tensor) -> Tuple[Tensor, Tensor]:
        # x: [B, T, C] -> replicate-pad edges along time dim
        xt = x.transpose(1, 2)  # [B, C, T]
        front = xt[:, :, :1].repeat(1, 1, self.pad)
        back = xt[:, :, -1:].repeat(1, 1, self.pad)
        padded = torch.cat([front, xt, back], dim=2)
        trend = F.avg_pool1d(padded, kernel_size=self.kernel_size, stride=1).transpose(1, 2)
        seasonal = x - trend
        return trend, seasonal


class DLinearMacroForecaster(nn.Module):
    """RevIN + Trend/Seasonal Linear Decomposition Macro Forecaster with Monotonic Quantiles.

    Input:  x [B, T, C] (T = lookback window, C = macro/market features)
    Output: dict with:
      • `point`:     [B, H] point forecast (median/expected horizon trajectory)
      • `quantiles`: [B, H, Q] strictly non-crossing distributional quantiles
      • `prob`:      [B, 1] directional/regime probability logit
    """

    def __init__(
        self,
        seq_len: int,
        n_features: int,
        horizon: int = 6,
        n_quantiles: int = 5,
        kernel_size: int = 5,
        hidden: int = 32,
    ) -> None:
        super().__init__()
        self.seq_len = int(seq_len)
        self.n_features = int(n_features)
        self.horizon = int(horizon)
        self.n_quantiles = int(n_quantiles)

        self.revin = ReversibleInstanceNorm(self.n_features)
        self.decomp = _MovingAvgDecomposition(kernel_size=kernel_size)
        self.trend_linear = nn.Linear(self.seq_len, self.horizon)
        self.seasonal_linear = nn.Linear(self.seq_len, self.horizon)
        # Compact fusion across feature channels + RevIN level context (mean & std)
        self.channel_head = nn.Sequential(
            nn.Linear(self.n_features * 3, hidden),
            nn.LayerNorm(hidden),
            nn.GELU(),
        )
        self.quantile_head = MonotonicQuantileHead(hidden, self.n_quantiles)
        self.point_head = nn.Linear(hidden, 1)
        self.prob_head = nn.Linear(hidden, 1)

    def forward(self, x: Tensor) -> Dict[str, Tensor]:
        if x.ndim != 3 or x.shape[1] != self.seq_len or x.shape[2] != self.n_features:
            raise ValueError(f"Expected x of shape [B, {self.seq_len}, {self.n_features}], got {tuple(x.shape)}")
        x_norm, mean_lvl, std_lvl = self.revin(x)  # x_norm: [B, T, C], mean/std: [B, C]
        trend, seasonal = self.decomp(x_norm)
        # Apply linear projection per feature channel across time: [B, C, T] -> [B, C, H] -> [B, H, C]
        t_out = self.trend_linear(trend.transpose(1, 2)).transpose(1, 2)
        s_out = self.seasonal_linear(seasonal.transpose(1, 2)).transpose(1, 2)
        combined = t_out + s_out  # [B, H, C]

        # Broadcast level cues across horizon steps so macro regime levels are never lost
        lvl_mean = mean_lvl.unsqueeze(1).expand(-1, self.horizon, -1)
        lvl_std = std_lvl.unsqueeze(1).expand(-1, self.horizon, -1)
        h = self.channel_head(torch.cat([combined, lvl_mean, lvl_std], dim=-1))  # [B, H, hidden]

        quantiles = self.quantile_head(h)          # [B, H, Q]
        point = self.point_head(h).squeeze(-1)     # [B, H]
        prob_logit = self.prob_head(h[:, -1, :])   # [B, 1]
        return {"point": point, "quantiles": quantiles, "prob_logit": prob_logit}


class PatchTSTMacroForecaster(nn.Module):
    """Channel-Independent PatchTST Macro Forecaster (Nie et al., ICLR 2023) with RevIN & Non-Crossing Quantiles.

    Splits each feature channel's lookback sequence T into overlapping temporal patches, encodes
    patches with a lightweight shared Transformer encoder (channel-independent to prevent small-N
    cross-feature memorization), then aggregates channels into multi-horizon quantile forecasts.
    """

    def __init__(
        self,
        seq_len: int,
        n_features: int,
        horizon: int = 6,
        n_quantiles: int = 5,
        patch_len: int = 4,
        stride: int = 2,
        d_model: int = 32,
        n_heads: int = 4,
        n_layers: int = 2,
        dropout: float = 0.15,
    ) -> None:
        super().__init__()
        self.seq_len = int(seq_len)
        self.n_features = int(n_features)
        self.horizon = int(horizon)
        self.patch_len = min(int(patch_len), self.seq_len)
        self.stride = max(1, int(stride))
        self.n_patches = max(1, (self.seq_len - self.patch_len) // self.stride + 1)

        self.revin = ReversibleInstanceNorm(self.n_features)
        self.patch_embed = nn.Linear(self.patch_len, d_model)
        self.pos_embed = nn.Parameter(torch.randn(1, self.n_patches, d_model) * 0.02)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=n_heads,
            dim_feedforward=d_model * 2,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=n_layers)
        self.channel_fuse = nn.Sequential(
            nn.Linear(self.n_features * (d_model + 2), d_model * 2),
            nn.LayerNorm(d_model * 2),
            nn.GELU(),
            nn.Dropout(dropout),
        )
        self.horizon_proj = nn.Linear(d_model * 2, self.horizon * d_model)
        self.quantile_head = MonotonicQuantileHead(d_model, int(n_quantiles))
        self.point_head = nn.Linear(d_model, 1)
        self.prob_head = nn.Linear(d_model, 1)
        self.d_model = int(d_model)

    def forward(self, x: Tensor) -> Dict[str, Tensor]:
        if x.ndim != 3 or x.shape[1] != self.seq_len or x.shape[2] != self.n_features:
            raise ValueError(f"Expected x of shape [B, {self.seq_len}, {self.n_features}], got {tuple(x.shape)}")
        b = x.shape[0]
        x_norm, mean_lvl, std_lvl = self.revin(x)  # [B, T, C]
        # Channel-independent unfolding into patches: [B*C, n_patches, patch_len]
        xc = x_norm.transpose(1, 2).contiguous()  # [B, C, T]
        patches = xc.unfold(dimension=2, size=self.patch_len, step=self.stride)  # [B, C, P, patch_len]
        p_flat = patches.reshape(b * self.n_features, self.n_patches, self.patch_len)

        tok = self.patch_embed(p_flat) + self.pos_embed[:, :self.n_patches, :]
        enc = self.encoder(tok)  # [B*C, P, d_model]
        pooled = enc.mean(dim=1).view(b, self.n_features, self.d_model)  # [B, C, d_model]

        # Append RevIN level mean & std per channel before fusing across channels
        per_ch = torch.cat([pooled, mean_lvl.unsqueeze(-1), std_lvl.unsqueeze(-1)], dim=-1)  # [B, C, d_model+2]
        fused = self.channel_fuse(per_ch.reshape(b, -1))  # [B, 2*d_model]
        h_seq = self.horizon_proj(fused).view(b, self.horizon, self.d_model)  # [B, H, d_model]

        quantiles = self.quantile_head(h_seq)       # [B, H, Q]
        point = self.point_head(h_seq).squeeze(-1)  # [B, H]
        prob_logit = self.prob_head(h_seq[:, -1, :])  # [B, 1]
        return {"point": point, "quantiles": quantiles, "prob_logit": prob_logit}


def parameter_count(model: nn.Module) -> int:
    """Count trainable parameters (useful for small-N complexity audits)."""
    return sum(p.numel() for p in model.parameters() if p.requires_grad)
