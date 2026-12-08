"""Masked multi-task objectives; uncertainty weights are not probability intervals."""
from __future__ import annotations
import torch
from torch import Tensor,nn
import torch.nn.functional as F


class MultiTaskLoss(nn.Module):
    """Bounded homoscedastic weighting over task/horizon cells.

    Focal classification weighting is a training surrogate, not an exact
    homoscedastic likelihood. Fit probability calibration on separate data.
    Missing labels contribute neither data loss nor uncertainty regularization.
    """
    def __init__(self, task_types: tuple[str,...], horizons: int, focal_tasks: tuple[int,...] = (), gamma: float = 2.) -> None:
        super().__init__()
        if any(t not in ('binary','regression') for t in task_types):
            raise ValueError('Unknown task type')
        self.task_types,self.focal_tasks,self.gamma = task_types,focal_tasks,gamma
        self.raw_log_variance = nn.Parameter(torch.zeros(horizons,len(task_types)))

    def forward(self, prediction: Tensor, target: Tensor, known: Tensor) -> Tensor:
        if prediction.shape != target.shape or known.shape != target.shape:
            raise ValueError('Predictions, targets and known mask must have shape [B,H,K]')
        if not torch.isfinite(prediction).all():
            raise ValueError('Nonfinite predictions')
        mask = known.bool() & torch.isfinite(target)
        y = torch.where(mask,target,torch.zeros_like(target))
        variance = 6*torch.tanh(self.raw_log_variance/6)
        losses = []
        for j,kind in enumerate(self.task_types):
            if kind=='binary':
                if ((y[:,:,j][mask[:,:,j]]!=0)&(y[:,:,j][mask[:,:,j]]!=1)).any():
                    raise ValueError('Binary target must be zero or one')
                loss = F.binary_cross_entropy_with_logits(prediction[:,:,j],y[:,:,j],reduction='none')
                if j in self.focal_tasks:
                    loss = (1-torch.exp(-loss)).pow(self.gamma)*loss
                coefficient = 1.
            else:
                loss = (prediction[:,:,j]-y[:,:,j]).square()
                coefficient = .5
            counts = mask[:,:,j].sum(0)
            average = (loss*mask[:,:,j]).sum(0)/counts.clamp_min(1)
            weighted = coefficient*torch.exp(-variance[:,j])*average + .5*variance[:,j]
            losses.extend(weighted[counts>0].unbind())
        return torch.stack(losses).mean() if losses else prediction.sum()*0


class FactorNeutralizationLayer(nn.Module):
    """Differentiable orthogonal projection stripping known risk-factor exposures from alpha scores.

    Given alpha scores `z` of shape [B, N] (or [B, N, 1]) and factor exposure matrix `exposures`
    of shape [B, N, K] (e.g., market beta, duration beta, FX beta, sector dummies), returns:
        z_neutral = z - B (B^T B + reg * I)^{-1} B^T z
    """
    def __init__(self, ridge: float = 1e-4) -> None:
        super().__init__()
        self.ridge = float(ridge)

    def forward(self, scores: Tensor, exposures: Tensor) -> Tensor:
        squeeze = scores.ndim == 2
        z = scores.unsqueeze(-1) if squeeze else scores  # [B, N, D]
        if exposures.ndim != 3 or exposures.shape[:2] != z.shape[:2]:
            raise ValueError('exposures must have shape [B, N, K] matching scores [B, N]')
        k = exposures.shape[-1]
        bt = exposures.transpose(-1, -2)                 # [B, K, N]
        gram = torch.bmm(bt, exposures)                  # [B, K, K]
        eye = torch.eye(k, device=scores.device, dtype=scores.dtype).unsqueeze(0)
        beta = torch.linalg.solve(gram + self.ridge * eye, torch.bmm(bt, z))
        neutral = z - torch.bmm(exposures, beta)
        return neutral.squeeze(-1) if squeeze else neutral


class DifferentiablePortfolioLoss(nn.Module):
    """End-to-end TC-aware, market-impact-aware, CVaR-penalized negative Sharpe ratio loss.

    Operates on predicted asset weight paths `weights` [B, T, M] and realized asset returns
    `asset_returns` [B, T, M]:
      R_net,t = sum_m w_{t,m} r_{t,m} - c_linear * ||w_t - w_{t-1}||_1 - c_impact * ||w_t - w_{t-1}||_2^2
      Loss = -Sharpe(R_net) + lambda_cvar * CVaR_alpha(-R_net) + lambda_turn * mean(||dw||_1)
    """
    def __init__(
        self,
        transaction_cost: float = 0.0005,
        impact_cost: float = 0.0002,
        turnover_penalty: float = 0.01,
        cvar_weight: float = 0.15,
        cvar_alpha: float = 0.05,
        eps: float = 1e-6,
    ) -> None:
        super().__init__()
        self.c_lin = float(transaction_cost)
        self.c_imp = float(impact_cost)
        self.lam_turn = float(turnover_penalty)
        self.lam_cvar = float(cvar_weight)
        self.cvar_alpha = float(cvar_alpha)
        self.eps = float(eps)

    def forward(
        self,
        weights: Tensor,
        asset_returns: Tensor,
        prev_weights: Tensor | None = None,
    ) -> Tensor:
        if weights.ndim != 3 or weights.shape != asset_returns.shape:
            raise ValueError('weights and asset_returns must have shape [B, T, M]')
        if prev_weights is None:
            w0 = torch.zeros_like(weights[:, :1, :])
        else:
            w0 = prev_weights.unsqueeze(1) if prev_weights.ndim == 2 else prev_weights
        w_prev = torch.cat([w0, weights[:, :-1, :]], dim=1)
        dw = weights - w_prev
        l1_turn = dw.abs().sum(dim=-1)          # [B, T]
        l2_imp = dw.square().sum(dim=-1)        # [B, T]
        gross = (weights * asset_returns).sum(dim=-1)
        net = gross - self.c_lin * l1_turn - self.c_imp * l2_imp

        mu = net.mean(dim=-1)
        sd = torch.sqrt(net.var(dim=-1, unbiased=False) + self.eps)
        sharpe = mu / sd

        # Differentiable empirical CVaR of losses (-net)
        losses = -net
        t_steps = losses.shape[-1]
        k_tail = max(1, int(round(t_steps * self.cvar_alpha)))
        tail_losses = torch.topk(losses, k=k_tail, dim=-1).values
        cvar = tail_losses.mean(dim=-1)

        obj = -sharpe + self.lam_cvar * cvar + self.lam_turn * l1_turn.mean(dim=-1)
        return obj.mean()


class DifferentiableRankICLoss(nn.Module):
    """Cross-sectional Information Coefficient (Pearson / soft-rank correlation) loss for alpha ranking.

    Maximizes cross-sectional correlation between predicted alpha scores [B, N] and forward
    returns [B, N], preventing MSE shrinkage-to-zero collapse in low-SNR financial panels.
    """
    def __init__(self, eps: float = 1e-6) -> None:
        super().__init__()
        self.eps = float(eps)

    def forward(self, predictions: Tensor, targets: Tensor, mask: Tensor | None = None) -> Tensor:
        if predictions.shape != targets.shape or predictions.ndim != 2:
            raise ValueError('predictions and targets must have shape [B, N]')
        if mask is None:
            m = torch.isfinite(targets) & torch.isfinite(predictions)
        else:
            m = mask.bool() & torch.isfinite(targets) & torch.isfinite(predictions)
        mf = m.to(predictions.dtype)
        denom = mf.sum(dim=-1, keepdim=True).clamp_min(1.0)
        p_clean = torch.where(m, predictions, torch.zeros_like(predictions))
        t_clean = torch.where(m, targets, torch.zeros_like(targets))
        p_mu = (p_clean * mf).sum(dim=-1, keepdim=True) / denom
        t_mu = (t_clean * mf).sum(dim=-1, keepdim=True) / denom
        dp = (p_clean - p_mu) * mf
        dt = (t_clean - t_mu) * mf
        cov = (dp * dt).sum(dim=-1)
        std_p = torch.sqrt(dp.square().sum(dim=-1) + self.eps)
        std_t = torch.sqrt(dt.square().sum(dim=-1) + self.eps)
        ic = cov / (std_p * std_t)
        valid_rows = m.sum(dim=-1) >= 2
        if not valid_rows.any():
            return predictions.sum() * 0.0
        return -ic[valid_rows].mean()


class PinballQuantileLoss(nn.Module):
    """Multi-quantile pinball loss with smooth non-crossing penalty for distributional macro/return heads.

    Expects `predictions` of shape [B, H, Q] (or [B, Q]), `targets` of shape [B, H] (or [B]),
    and monotonically ordered `quantiles` (default: 10%, 25%, 50%, 75%, 90%).
    """
    def __init__(self, quantiles: tuple[float, ...] = (0.10, 0.25, 0.50, 0.75, 0.90), crossing_penalty: float = 0.5) -> None:
        super().__init__()
        if len(quantiles) < 2 or any(not (0.0 < q < 1.0) for q in quantiles) or list(quantiles) != sorted(quantiles):
            raise ValueError('quantiles must be strictly sorted in (0, 1)')
        self.register_buffer('q', torch.tensor(quantiles, dtype=torch.float32))
        self.crossing_penalty = float(crossing_penalty)

    def forward(self, predictions: Tensor, targets: Tensor, mask: Tensor | None = None) -> Tensor:
        if predictions.shape[:-1] != targets.shape or predictions.shape[-1] != self.q.numel():
            raise ValueError('predictions [..., Q] must match targets [...] and quantile count Q')
        q = self.q.to(device=predictions.device, dtype=predictions.dtype)
        err = targets.unsqueeze(-1) - predictions
        pinball = torch.maximum(q * err, (q - 1.0) * err)
        # Non-crossing hinge penalty: penalize q_{i} > q_{i+1}
        cross = F.relu(predictions[..., :-1] - predictions[..., 1:]).mean(dim=-1, keepdim=True)
        total = pinball.mean(dim=-1) + self.crossing_penalty * cross.squeeze(-1)
        if mask is not None:
            m = mask.bool() & torch.isfinite(targets)
            if not m.any():
                return predictions.sum() * 0.0
            return total[m].mean()
        return total.mean()
