"""Bounded, versioned sequence-network research profiles (no Torch import in API process)."""
from dataclasses import asdict,dataclass,replace
import hashlib
import json
import os

@dataclass(frozen=True)
class DeepConfig:
    profile:str='expanded'
    architecture:str='modular'
    hidden:int=64
    layers:int=2
    attention_heads:int=4
    dropout:float=.25
    seeds:int=5
    epochs:int=150
    patience:int=15
    learning_rate:float=.001
    weight_decay:float=.001
    gradient_clip:float=1.
    recent_half_life_months:int=120
    seed_budget_seconds:int=120
    batch_size:int=64
    # Wide & Deep (Cheng et al. 2016): a linear path from the latest month's inputs to every task logit, so the network
    # can always fall back on the linear signal and learns only the non-linear residual.
    wide:bool=False
    # Gaussian noise added to standardized inputs while training (Bishop 1995: equivalent to Tikhonov regularization).
    input_noise:float=0.
    # Early stopping on rare events: extend the chronological validation block back (to at most 35% of windows) until
    # every task with positives in training has at least this many positives to validate on. 0 = fixed 15% block.
    min_val_positives:int=0
    # RevIN (Reversible Instance Normalization) across the 24m sequence window for non-stationary macro regimes.
    use_revin:bool=False

PROFILES={
 'reference':DeepConfig(profile='reference',architecture='shared',hidden=32,layers=1,attention_heads=0,dropout=.2),
 'expanded':DeepConfig(),
 'research_xl':DeepConfig(profile='research_xl',hidden=256,layers=4,attention_heads=8,dropout=.35,weight_decay=.003,batch_size=32),
 # Small sample, non-stationary: less capacity and more regularization. Walk-forward A/B on 2026-12-07: calibrated
 # Brier skill at least as good as 'expanded' on 6 of 9 tasks with ~20x fewer parameters; the wide linear path made it
 # worse on all 9 and is left off (docs/neural_network_upgrade_2026-12.md).
 'compact':DeepConfig(profile='compact',hidden=16,layers=1,attention_heads=0,dropout=.3,weight_decay=.01,batch_size=32,input_noise=.1),
 'revin_compact':DeepConfig(profile='revin_compact',hidden=32,layers=1,attention_heads=4,dropout=.25,weight_decay=.005,batch_size=32,input_noise=.05,use_revin=True),
}
# Fields added after profiles were fingerprinted: left out of the fingerprint while at their defaults, so existing
# profiles keep their fingerprints (and their fold caches and live-record cohorts).
_LATER_FIELDS={'wide':False,'input_noise':0.,'min_val_positives':0,'use_revin':False}

def validate(config:DeepConfig):
    if config.architecture not in ('shared','modular'):raise ValueError('Unknown neural architecture')
    for key,low,high in [('hidden',16,512),('layers',1,6),('attention_heads',0,16),('seeds',1,9),('epochs',1,300),('patience',1,40),('recent_half_life_months',12,360),('seed_budget_seconds',1,600),('batch_size',8,256)]:
        value=getattr(config,key)
        if isinstance(value,bool) or not isinstance(value,int) or not low<=value<=high:raise ValueError(f'Invalid deep-model {key}')
    if config.attention_heads and config.hidden%config.attention_heads:raise ValueError('Hidden units must divide evenly among attention heads')
    if not isinstance(config.wide,bool) or not isinstance(config.use_revin,bool) or not 0<=config.input_noise<=1:raise ValueError('Invalid wide/RevIN path or input noise')
    if isinstance(config.min_val_positives,bool) or not isinstance(config.min_val_positives,int) or not 0<=config.min_val_positives<=50:raise ValueError('Invalid minimum validation positives')
    if not 0<=config.dropout<.8 or not 0<config.learning_rate<=.01 or not 0<=config.weight_decay<=.1 or not 0<config.gradient_clip<=10:raise ValueError('Invalid network optimization settings')
    return config


def configured():
    name=os.getenv('ML_DEEP_PROFILE','expanded')
    if name not in PROFILES:raise ValueError('ML_DEEP_PROFILE must be one of '+', '.join(PROFILES))
    cfg=PROFILES[name]
    changes={}
    for field,env in [('seeds','ML_DEEP_SEEDS'),('epochs','ML_DEEP_EPOCHS'),('seed_budget_seconds','ML_DEEP_SEED_SECONDS')]:
        if os.getenv(env):changes[field]=int(os.environ[env])
    return validate(replace(cfg,**changes))


def fingerprint(cfg=None):
    cfg=cfg or configured()
    config={k:v for k,v in asdict(cfg).items() if not (k in _LATER_FIELDS and v==_LATER_FIELDS[k])}
    return hashlib.sha256(json.dumps({'protocol':'modular-terminal-context-v7','config':config},sort_keys=True).encode()).hexdigest()[:12]


def model_key(cfg=None):return 'deep_sequence__'+fingerprint(cfg)


def catalogue():
    cfg=configured()
    from api.ml.modular import STAGES
    from api.ml.context import SPECS
    return {'configured_modules':['rates_credit','real_economy','market_prices','macro_factors','news','release_surprises','stock_screen','valuation_breadth','transport_activity','options_market',*sorted({v[2] for v in SPECS.values()})],'stages':STAGES,'configured':asdict(cfg),'fingerprint':fingerprint(cfg),'forecast_key':model_key(cfg),'profiles':{k:asdict(v) for k,v in PROFILES.items()},
      'learning':'Scheduled refits learn only from matured observed labels. Recent training examples are weighted with a 120-month default half-life. No self-generated labels.',
      'validation':'Chronological holdout, label-horizon purge, train-only scalers/PCA, early stopping, gradient clipping and per-profile immutable forecast keys.',
      'promotion':'Network size does not establish accuracy. Existing walk-forward significance, live evidence and human approval gates remain required. Architecture changes reset the deep live-record cohort.',
      'limits':'XL is an opt-in research profile, not a promised accuracy gain. Per-seed wall-clock limits and one shared worker protect the local app.'}
