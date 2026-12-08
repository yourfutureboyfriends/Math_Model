"""TFT-style multi-horizon adapter for domain experts and an origin-frozen graph.

Input contracts: specialists [B,T,S,D], graph attributes [B,N,F], directed
edge_index [2,E] (source -> destination), known-future covariates [B,12,K].
Graph covariates are computed at the forecast origin, never from future graphs.
This is a domain-specialist adaptation, not a byte-for-byte port of Google's TFT.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import torch
from torch import Tensor, nn
import torch.nn.functional as F

from api.ml.institutional.fusion import FiLMModulator, GraphCrossAttentionLayer


class ReversibleInstanceNorm(nn.Module):
    """RevIN (Kim et al.): normalizes non-stationary time-series windows across time `T`
    with learnable affine parameters, and returns (mean, std) level summaries so macro
    models retain regime level cues (e.g. ZIRP vs 5% rates) without gradient instability."""
    def __init__(self, features: int, eps: float = 1e-5) -> None:
        super().__init__()
        self.eps = float(eps)
        self.gamma = nn.Parameter(torch.ones(features))
        self.beta = nn.Parameter(torch.zeros(features))

    def forward(self, x: Tensor) -> tuple[Tensor, Tensor, Tensor]:
        # x: [B, T, ...] -> normalize along dim=1 (time)
        mean = x.mean(dim=1, keepdim=True)
        std = torch.sqrt(x.var(dim=1, unbiased=False, keepdim=True) + self.eps)
        x_norm = (x - mean) / std
        shape = [1] * (x.ndim - 1) + [-1]
        x_norm = x_norm * self.gamma.view(*shape) + self.beta.view(*shape)
        return x_norm, mean.squeeze(1), std.squeeze(1)


class ExponentialMIDASEncoder(nn.Module):
    """Mixed-Frequency Almon/Exponential MIDAS encoder (Ghysels et al., differentiable PyTorch).

    Projects trailing daily/weekly market-stress streams `[B, L_hf, F_hf]` (OFR repo, CBOE vol,
    DTCC swaps/CDX, CFTC COT) into a compact origin representation `[B, hidden]` using only 2
    learnable decay/shape parameters per input channel (preventing high-frequency overfitting).
    """
    def __init__(self, hf_features: int, hidden: int, dropout: float = 0.1) -> None:
        super().__init__()
        self.hf_features = int(hf_features)
        self.theta1 = nn.Parameter(torch.zeros(hf_features))
        self.theta2 = nn.Parameter(torch.full((hf_features,), -0.15))
        self.proj = nn.Sequential(
            nn.Linear(hf_features * 2, hidden),
            nn.LayerNorm(hidden),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden, hidden),
        )

    def forward(self, hf: Tensor) -> Tensor:
        if hf.ndim != 3 or hf.shape[-1] != self.hf_features or hf.shape[1] < 1:
            raise ValueError('hf must have shape [B, L_hf>=1, F_hf]')
        l_hf = hf.shape[1]
        # Recency lags k = L-1 .. 0 (0 = most recent day) normalized to [0, 1]
        lags = torch.linspace(1.0, 0.0, l_hf, device=hf.device, dtype=hf.dtype).unsqueeze(-1)  # [L, 1]
        # Negative quadratic decay keeps weights peaked near recent observations
        logits = self.theta1.unsqueeze(0) * lags - F.softplus(self.theta2).unsqueeze(0) * (lags ** 2)
        weights = torch.softmax(logits, dim=0)  # [L, F]
        weighted_mean = (hf * weights.unsqueeze(0)).sum(dim=1)        # [B, F]
        weighted_vol = torch.sqrt(((hf - weighted_mean.unsqueeze(1)).square() * weights.unsqueeze(0)).sum(dim=1) + 1e-6)
        return self.proj(torch.cat([weighted_mean, weighted_vol], dim=-1))


class InvertedDomainAttention(nn.Module):
    """iTransformer-style channel/domain self-attention across the S economic specialist domains.

    Allows funding stress, credit, yield curve, FX, and real-economy specialist tokens to attend
    explicitly to each other at every time step before VSN pooling.
    """
    def __init__(self, hidden: int, heads: int = 4, dropout: float = 0.1) -> None:
        super().__init__()
        self.attn = nn.MultiheadAttention(hidden, heads, dropout=dropout, batch_first=True)
        self.norm1 = nn.LayerNorm(hidden)
        self.ff = nn.Sequential(nn.Linear(hidden, hidden * 2), nn.GELU(), nn.Dropout(dropout), nn.Linear(hidden * 2, hidden))
        self.norm2 = nn.LayerNorm(hidden)

    def forward(self, x: Tensor, available: Tensor | None = None) -> Tensor:
        # x: [B, T, S, H]
        b, t, s, h = x.shape
        flat = x.reshape(b * t, s, h)
        key_pad = (~available.reshape(b * t, s)) if available is not None else None
        out, _ = self.attn(flat, flat, flat, key_padding_mask=key_pad, need_weights=False)
        flat = self.norm1(flat + out)
        flat = self.norm2(flat + self.ff(flat))
        return flat.view(b, t, s, h)


class MonotonicQuantileHead(nn.Module):
    """Distributional quantile head enforcing strict non-crossing q_0 <= q_1 <= ... <= q_{Q-1}."""
    def __init__(self, hidden: int, n_quantiles: int) -> None:
        super().__init__()
        if n_quantiles < 2:
            raise ValueError('Need at least 2 quantiles')
        self.base = nn.Linear(hidden, 1)
        self.deltas = nn.Linear(hidden, n_quantiles - 1)

    def forward(self, x: Tensor) -> Tensor:
        q0 = self.base(x)
        inc = F.softplus(self.deltas(x))
        return torch.cat([q0, q0 + torch.cumsum(inc, dim=-1)], dim=-1)


class GatedResidualNetwork(nn.Module):
    """Context-conditioned GRN with gated skip connection and layer normalization."""
    def __init__(self, inputs: int, hidden: int, output: int, context: int = 0, dropout: float = .1) -> None:
        super().__init__()
        self.first = nn.Linear(inputs, hidden)
        self.context = nn.Linear(context, hidden, bias=False) if context else None
        self.second = nn.Linear(hidden, output)
        self.gate = nn.Linear(output, 2 * output)
        self.skip = nn.Linear(inputs, output) if inputs != output else nn.Identity()
        self.dropout = nn.Dropout(dropout)
        self.norm = nn.LayerNorm(output)

    def forward(self, x: Tensor, context: Tensor | None = None) -> Tensor:
        h = self.first(x)
        if self.context is not None:
            if context is None:
                raise ValueError('GRN context is required')
            while context.ndim < h.ndim:
                context = context.unsqueeze(1)
            h = h + self.context(context)
        h = self.dropout(self.second(F.elu(h)))
        return self.norm(self.skip(x) + F.glu(self.gate(h), dim=-1))


class DenseGAT(nn.Module):
    """Small-graph equivalent of multi-head GAT; O(N²), explicitly capped.

    All edges are directed source->destination; self loops are added. Returned
    attention is [B,heads,destination,source]. It is not causal attribution.
    Each batch shares topology; node attributes may change at each origin.
    """
    def __init__(self, inputs: int, hidden: int, heads: int = 4, max_nodes: int = 256) -> None:
        super().__init__()
        if heads<1 or hidden<1 or hidden % heads:
            raise ValueError('hidden must be divisible by graph heads')
        self.heads, self.width, self.max_nodes = heads, hidden // heads, max_nodes
        self.projection = nn.Linear(inputs, hidden, bias=False)
        self.a_source = nn.Parameter(torch.empty(heads, self.width))
        self.a_destination = nn.Parameter(torch.empty(heads, self.width))
        nn.init.xavier_uniform_(self.a_source)
        nn.init.xavier_uniform_(self.a_destination)
        self.norm = nn.LayerNorm(hidden)

    def forward(self, nodes: Tensor, edge_index: Tensor, edge_weight: Tensor | None = None, *, allowed_mask: Tensor | None = None) -> tuple[Tensor, Tensor]:
        b, n, _ = nodes.shape
        if not 1 <= n <= self.max_nodes or not torch.isfinite(nodes).all():
            raise ValueError('Invalid graph size or attributes')
        if edge_index.dtype != torch.long or edge_index.ndim != 2 or edge_index.shape[0] != 2:
            raise ValueError('edge_index must be int64 [2,E]')
        if edge_index.numel() and (edge_index.min() < 0 or edge_index.max() >= n):
            raise ValueError('Graph edge index out of bounds')
        mask = torch.eye(n, dtype=torch.bool, device=nodes.device)
        prior = nodes.new_ones(n,n)
        if edge_weight is not None:
            if edge_weight.shape!=(edge_index.shape[1],) or not torch.isfinite(edge_weight).all() or (edge_weight<0).any():
                raise ValueError('Nonnegative finite graph edge priors required')
        if edge_index.numel():
            magnitude = nodes.new_ones(edge_index.shape[1]) if edge_weight is None else edge_weight.to(nodes.device)
            mask[edge_index[1], edge_index[0]] = magnitude>0
            prior[edge_index[1], edge_index[0]] = magnitude.clamp_min(1e-12)
        if allowed_mask is None:
            mask.fill_diagonal_(True)
            prior.fill_diagonal_(1.)
        else:
            if allowed_mask.dtype!=torch.bool or allowed_mask.shape!=(n,n):raise ValueError('Invalid causal mask')
            mask = mask & allowed_mask.to(nodes.device)
        empty = ~mask.any(-1)
        # Safe softmax for roots; zero the placeholder afterward (no message).
        safe_mask=mask.clone()
        safe_mask[empty,empty]=True
        z = self.projection(nodes).view(b, n, self.heads, self.width)
        src = torch.einsum('bnhd,hd->bhn', z, self.a_source)
        dst = torch.einsum('bnhd,hd->bhn', z, self.a_destination)
        scores = F.leaky_relu(dst.unsqueeze(-1) + src.unsqueeze(-2), .2) + prior.log()
        weights = scores.masked_fill(~safe_mask, -torch.inf).softmax(-1)
        weights = weights.masked_fill(~mask,0.)
        embedded = torch.einsum('bhij,bjhd->bihd', weights, z).reshape(b, n, -1)
        if allowed_mask is not None:embedded=embedded+z.reshape(b,n,-1)  # local state residual, no extra graph edge
        return self.norm(F.elu(embedded)), weights


class GraphEncoder(nn.Module):
    """Two GAT layers and masked pooling to TFT's origin-static covariates."""
    def __init__(self, inputs: int, hidden: int, heads: int = 4) -> None:
        super().__init__()
        self.first = DenseGAT(inputs, hidden, heads)
        self.second = DenseGAT(hidden, hidden, heads)

    def forward(self, nodes: Tensor, edges: Tensor, edge_weight: Tensor | None = None,
                causal_mask: Tensor | None = None, node_mask: Tensor | None = None) -> tuple[Tensor, Tensor, Tensor]:
        z, _ = self.first(nodes, edges, edge_weight, allowed_mask=causal_mask)
        z, attention = self.second(z, edges, edge_weight, allowed_mask=causal_mask)
        if node_mask is not None:
            m = node_mask.to(z.device, dtype=z.dtype).unsqueeze(-1)
            pooled = (z * m).sum(1) / m.sum(1).clamp_min(1.0)
        else:
            pooled = z.mean(1)
        return pooled, z, attention


class SparseDomainMoE(nn.Module):
    """Top-k domain dispatch: only selected token/expert pairs are evaluated.

    No capacity dropping. All inputs have fixed shape and a domain-level
    availability mask. Include value-level missing indicators in domain inputs.
    The router's soft probabilities and VSN prior preserve router gradients.
    """
    def __init__(self, domains: int, inputs: int, hidden: int, top_k: int = 2) -> None:
        super().__init__()
        if not 1 <= top_k <= domains:
            raise ValueError('Invalid expert top_k')
        self.domains, self.hidden, self.top_k = domains, hidden, top_k
        self.router = nn.Linear(domains * inputs, domains)
        self.experts = nn.ModuleList([
            nn.Sequential(nn.Linear(inputs, hidden), nn.GELU(), nn.Linear(hidden, hidden))
            for _ in range(domains)
        ])

    def forward(self, x: Tensor, available: Tensor | None = None) -> tuple[Tensor, Tensor, Tensor]:
        if x.ndim != 4 or x.shape[2] != self.domains or not torch.isfinite(x).all():
            raise ValueError('Expected finite specialist inputs [B,T,S,D]')
        b, t, s, d = x.shape
        available = torch.ones((b,t,s), dtype=torch.bool, device=x.device) if available is None else available
        if available.shape != (b,t,s) or available.dtype != torch.bool or not available.any(-1).all():
            raise ValueError('Every token requires at least one available specialist')
        clean = x.masked_fill(~available.unsqueeze(-1), 0.)
        logits = self.router(clean.reshape(b*t, s*d)).float()
        availability = available.reshape(b*t, s)
        probabilities = logits.masked_fill(~availability, -torch.inf).softmax(-1)
        selected = probabilities.topk(self.top_k, dim=-1).indices
        gates = torch.zeros_like(probabilities).scatter(1, selected, 1.) * availability
        prior = probabilities * gates
        prior = prior / prior.sum(-1, keepdim=True)
        flat = clean.reshape(b*t,s,d)
        encoded = x.new_zeros(b*t,s,self.hidden)
        for i, expert in enumerate(self.experts):
            rows = torch.nonzero(gates[:,i] > 0, as_tuple=True)[0]
            if len(rows):
                encoded[rows,i] = expert(flat[rows,i])
        # Switch-style balancing surrogate; no rare-regime accuracy guarantee.
        load = gates / gates.sum(-1, keepdim=True)
        balance = s * (probabilities.mean(0) * load.mean(0)).sum()
        return encoded.view(b,t,s,-1), prior.view(b,t,s), balance


class VariableSelectionNetwork(nn.Module):
    """Context-conditioned VSN over specialist representations, with router prior."""
    def __init__(self, variables: int, hidden: int, dropout: float) -> None:
        super().__init__()
        self.transforms = nn.ModuleList([GatedResidualNetwork(hidden,hidden,hidden,dropout=dropout) for _ in range(variables)])
        self.score = GatedResidualNetwork(variables*hidden,hidden,variables,hidden,dropout)

    def forward(self, x: Tensor, context: Tensor, prior: Tensor) -> tuple[Tensor, Tensor]:
        logits = self.score(x.flatten(-2),context)
        logits = (logits + prior.clamp_min(1e-12).log()).masked_fill(prior <= 0, -torch.inf)
        weights = logits.softmax(-1)
        transformed = torch.stack([layer(x[:,:,i]) for i,layer in enumerate(self.transforms)], dim=-2)
        return (transformed * weights.unsqueeze(-1)).sum(-2), weights


class InterpretableAttention(nn.Module):
    """Causal TFT-style attention: separate Q/K heads and shared value projection."""
    def __init__(self, hidden: int, heads: int, dropout: float) -> None:
        super().__init__()
        if heads<1 or hidden<1 or hidden % heads:
            raise ValueError('hidden must divide by temporal heads')
        self.heads, self.width = heads, hidden // heads
        self.query, self.key = nn.Linear(hidden,hidden), nn.Linear(hidden,hidden)
        self.value = nn.Linear(hidden,self.width)
        self.output = nn.Linear(self.width,hidden)
        self.dropout = nn.Dropout(dropout)

    def forward(self, x: Tensor, query_start: int) -> tuple[Tensor, Tensor]:
        b,n,_ = x.shape
        q = self.query(x[:,query_start:]).view(b,n-query_start,self.heads,self.width).transpose(1,2)
        k = self.key(x).view(b,n,self.heads,self.width).transpose(1,2)
        scores = q @ k.transpose(-1,-2) / math.sqrt(self.width)
        mask = torch.arange(n,device=x.device)[None,:] <= torch.arange(query_start,n,device=x.device)[:,None]
        weights = scores.masked_fill(~mask,-torch.inf).softmax(-1)
        attended = self.dropout(weights) @ self.value(x).unsqueeze(1)
        return self.output(attended.mean(1)), weights


@dataclass(frozen=True)
class ModelConfig:
    domains: int = 11
    domain_inputs: int = 16
    graph_inputs: int = 20
    known_future_inputs: int = 4
    tasks: int = 6
    hidden: int = 64
    heads: int = 4
    top_k: int = 2
    horizons: tuple[int,...] = (1,3,6,12)
    dropout: float = .1
    architecture_version: int = 2
    use_revin: bool = False
    use_domain_attention: bool = False
    use_film_regime: bool = False
    hf_features: int = 0
    quantiles: tuple[float, ...] = ()
    portfolio_assets: int = 0
    max_gross_leverage: float = 2.0

    def __post_init__(self) -> None:
        object.__setattr__(self,'horizons',tuple(self.horizons))
        object.__setattr__(self,'quantiles',tuple(self.quantiles))
        for name in ('domains','domain_inputs','graph_inputs','known_future_inputs','tasks','hidden','heads','top_k'):
            value = getattr(self,name)
            if isinstance(value,bool) or not isinstance(value,int) or value<1:
                raise ValueError('Positive integer model dimensions required: '+name)
        if type(self.architecture_version) is not int or self.architecture_version not in (1, 2, 3):
            raise ValueError('Unsupported MacroTFT architecture version')
        if self.hidden%self.heads or self.top_k>self.domains or not 0<=self.dropout<1:
            raise ValueError('Invalid attention, routing or dropout configuration')
        if not self.horizons or any(isinstance(h,bool) or not isinstance(h,int) or not 1<=h<=60 for h in self.horizons):
            raise ValueError('Horizon months must be integers in [1,60]')
        if self.hf_features < 0 or self.portfolio_assets < 0:
            raise ValueError('hf_features and portfolio_assets must be non-negative')


class MacroTFT(nn.Module):
    """Sparse domain MoE + GAT origin covariates + TFT-style multi-horizon head.

    Returns raw logits for binary tasks or locations for regression tasks;
    interpretation is specified separately in the immutable target schema.
    Padding is not supported: provide a fixed, fully observed/missing-flagged
    history. known_future must contain only origin-known quantities, e.g. calendar.
    """
    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        if not cfg.horizons or tuple(sorted(set(cfg.horizons))) != cfg.horizons or min(cfg.horizons)<1:
            raise ValueError('Horizons must be sorted, unique positive month counts')
        self.cfg = cfg
        h = cfg.hidden
        self.graph = GraphEncoder(cfg.graph_inputs,h,cfg.heads)
        self.debate_projection = nn.Linear(24,h,bias=False)
        nn.init.zeros_(self.debate_projection.weight)
        self.moe = SparseDomainMoE(cfg.domains,cfg.domain_inputs,h,cfg.top_k)
        self.vsn = VariableSelectionNetwork(cfg.domains,h,cfg.dropout)
        self.static_selection = GatedResidualNetwork(h,h,h,dropout=cfg.dropout)
        self.initial_hidden = nn.Linear(h,h)
        self.initial_cell = nn.Linear(h,h)
        self.future_projection = nn.Linear(cfg.known_future_inputs,h)
        self.encoder, self.decoder = nn.LSTM(h,h,batch_first=True), nn.LSTM(h,h,batch_first=True)
        self.local_gate = nn.Sequential(nn.Linear(h,2*h), nn.GLU())
        self.local_norm = nn.LayerNorm(h)
        self.enrichment = GatedResidualNetwork(h,h,h,h,cfg.dropout)
        self.attention = InterpretableAttention(h,cfg.heads,cfg.dropout)
        self.attention_gate = nn.Sequential(nn.Linear(h,2*h), nn.GLU())
        self.attention_norm = nn.LayerNorm(h)
        self.positionwise = GatedResidualNetwork(h,h,h,dropout=cfg.dropout)
        self.final_gate = nn.Sequential(nn.Linear(h,2*h), nn.GLU())
        self.final_norm = nn.LayerNorm(h)
        self.reconstruction_head = nn.Linear(h,cfg.domains*cfg.domain_inputs)
        self.task_heads = nn.ModuleList([nn.Linear(h,1) for _ in range(cfg.tasks)])

        if cfg.architecture_version >= 2:
            self.graph_fusion = GraphCrossAttentionLayer(h, h, cfg.heads)
            self.horizon_embedding = nn.Embedding(max(cfg.horizons), h)
            nn.init.normal_(self.horizon_embedding.weight, std=.02)
            self.task_adapters = nn.ModuleList([
                nn.Sequential(nn.Linear(h, max(1, h // 4)), nn.GELU(), nn.Linear(max(1, h // 4), h))
                for _ in range(cfg.tasks)
            ])
            for adapter in self.task_adapters:
                nn.init.zeros_(adapter[-1].weight)
                nn.init.zeros_(adapter[-1].bias)

        # Stage 3 v3 institutional blocks (opt-in via architecture_version=3 or explicit flags)
        self._use_revin = bool(cfg.use_revin or cfg.architecture_version == 3)
        self._use_domain_attn = bool(cfg.use_domain_attention or cfg.architecture_version == 3)
        self._use_film = bool(cfg.use_film_regime or cfg.architecture_version == 3)
        if self._use_revin:
            self.revin = ReversibleInstanceNorm(cfg.domain_inputs)
            self.level_context = nn.Linear(cfg.domains * cfg.domain_inputs * 2, h)
        if self._use_domain_attn:
            self.domain_attention = InvertedDomainAttention(h, cfg.heads, cfg.dropout)
        if self._use_film:
            self.regime_film = FiLMModulator(h, h)
        if cfg.hf_features > 0:
            self.midas = ExponentialMIDASEncoder(cfg.hf_features, h, cfg.dropout)
        if cfg.quantiles:
            self.quantile_heads = nn.ModuleList([MonotonicQuantileHead(h, len(cfg.quantiles)) for _ in range(cfg.tasks)])
        if cfg.portfolio_assets > 0:
            self.portfolio_head = nn.Sequential(nn.Linear(h, h), nn.GELU(), nn.Linear(h, cfg.portfolio_assets))

    def forward(self, specialists: Tensor, graph_nodes: Tensor, edge_index: Tensor,
                known_future: Tensor, available: Tensor | None = None, edge_weight: Tensor | None = None,
                causal_mask: Tensor | None = None, debate_features: Tensor | None = None,
                hf_stream: Tensor | None = None, node_mask: Tensor | None = None) -> dict[str,Tensor]:
        if specialists.ndim!=4 or specialists.shape[2:]!=(self.cfg.domains,self.cfg.domain_inputs) or specialists.shape[1]<1:
            raise ValueError('Specialist input schema mismatch')
        if graph_nodes.ndim!=3 or graph_nodes.shape[0]!=specialists.shape[0] or graph_nodes.shape[-1]!=self.cfg.graph_inputs:
            raise ValueError('Graph input schema mismatch')
        if known_future.ndim!=3 or known_future.shape[0]!=specialists.shape[0] or known_future.shape[-1]!=self.cfg.known_future_inputs:
            raise ValueError('Known-future covariate schema mismatch')
        if known_future.shape[1] != max(self.cfg.horizons) or not torch.isfinite(known_future).all():
            raise ValueError('Supply all origin-known monthly decoder covariates through the maximum horizon')
        static, node_embeddings, graph_attention = self.graph(graph_nodes,edge_index,edge_weight,causal_mask,node_mask=node_mask)
        if debate_features is not None:
            if debate_features.shape!=(specialists.shape[0],24) or not torch.isfinite(debate_features).all():raise ValueError('Invalid debate feature schema')
            static = static + self.debate_projection(debate_features)
        if self.cfg.hf_features > 0 and hf_stream is not None:
            static = static + self.midas(hf_stream)
        spec_in = specialists
        if self._use_revin:
            spec_in, s_mean, s_std = self.revin(specialists)
            lvl = torch.cat([s_mean.flatten(1), s_std.flatten(1)], dim=-1)
            static = static + self.level_context(lvl)
        context = self.static_selection(static)
        encoded, prior, auxiliary = self.moe(spec_in,available)
        if self._use_domain_attn:
            encoded = self.domain_attention(encoded, available)
        selected, selection = self.vsn(encoded,context,prior)
        if self.cfg.architecture_version >= 2:
            selected = self.graph_fusion(selected, node_embeddings)
        if self._use_film:
            selected = self.regime_film(selected, context)
        initial = (self.initial_hidden(context).unsqueeze(0),self.initial_cell(context).unsqueeze(0))
        past, state = self.encoder(selected,initial)
        future_inputs = self.future_projection(known_future)
        if self.cfg.architecture_version >= 2:
            future_inputs = future_inputs + self.horizon_embedding.weight
        future, _ = self.decoder(future_inputs,state)
        local = self.local_norm(torch.cat([selected,future_inputs],1) + self.local_gate(torch.cat([past,future],1)))
        enriched = self.enrichment(local,context)
        attended, attention = self.attention(enriched,selected.shape[1])
        decoder = self.attention_norm(enriched[:,selected.shape[1]:] + self.attention_gate(attended))
        decoder = self.final_norm(local[:,selected.shape[1]:] + self.final_gate(self.positionwise(decoder)))
        ix = torch.tensor(self.cfg.horizons,device=decoder.device)-1
        horizon_states = decoder[:,ix]
        if self.cfg.architecture_version >= 2:
            task_reps = [horizon_states + adapter(horizon_states) for adapter in self.task_adapters]
            forecasts = torch.cat([head(rep) for head, rep in zip(self.task_heads, task_reps)], -1)
        else:
            task_reps = [horizon_states for _ in self.task_heads]
            forecasts = torch.cat([head(horizon_states) for head in self.task_heads], -1)
        out: dict[str, Tensor] = {
            'reconstruction':self.reconstruction_head(local[:,:selected.shape[1]]).view(specialists.shape),
            'predictions':forecasts,'load_balance':auxiliary,'variable_selection':selection,
            'routing':prior,'temporal_attention':attention,'graph_attention':graph_attention,
            'node_embeddings':node_embeddings,
        }
        if self.cfg.quantiles:
            # [B, H, K, Q] guaranteed non-crossing quantiles
            out['quantiles'] = torch.stack([qh(rep) for qh, rep in zip(self.quantile_heads, task_reps)], dim=-2)
        if self.cfg.portfolio_assets > 0:
            raw_w = torch.tanh(self.portfolio_head(horizon_states[:, 0]))
            gross = raw_w.abs().sum(dim=-1, keepdim=True).clamp_min(1.0)
            scale = torch.clamp(self.cfg.max_gross_leverage / gross, max=1.0)
            out['portfolio_weights'] = raw_w * scale
        return out


class MacroTFTDeepEnsemble(nn.Module):
    """Multi-seed deep ensemble over MacroTFT returning calibrated mean predictions and epistemic std."""
    def __init__(self, cfg: ModelConfig, seeds: tuple[int, ...] = (1729, 2027, 4099, 6151, 8191)) -> None:
        super().__init__()
        if len(seeds) < 2:
            raise ValueError('Deep ensemble requires at least 2 seeds')
        self.seeds = tuple(int(s) for s in seeds)
        members = []
        for s in self.seeds:
            torch.manual_seed(s)
            members.append(MacroTFT(cfg))
        self.members = nn.ModuleList(members)

    def forward(self, *args, **kwargs) -> dict[str, Tensor]:
        outs = [m(*args, **kwargs) for m in self.members]
        logits = torch.stack([o['predictions'] for o in outs], dim=0)
        probs = torch.sigmoid(logits)
        res: dict[str, Tensor] = {
            'predictions': logits.mean(dim=0),
            'probabilities': probs.mean(dim=0),
            'epistemic_std': probs.std(dim=0, unbiased=False),
            'member_logits': logits,
            'load_balance': torch.stack([o['load_balance'] for o in outs]).mean(),
        }
        if 'quantiles' in outs[0]:
            res['quantiles'] = torch.stack([o['quantiles'] for o in outs], dim=0).mean(dim=0)
        if 'portfolio_weights' in outs[0]:
            res['portfolio_weights'] = torch.stack([o['portfolio_weights'] for o in outs], dim=0).mean(dim=0)
        return res
