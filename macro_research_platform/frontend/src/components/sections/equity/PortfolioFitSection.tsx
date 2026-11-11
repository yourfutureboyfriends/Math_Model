// Portfolio Fit / Portfolio Analytics Section
// Shows portfolio analytics and fit metrics

import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { useEffect, useState } from 'react';
import { Minus, TrendingDown, TrendingUp } from 'lucide-react';
import { fixedDp } from '@/lib/format';

interface PortfolioFitMetrics {
  totalReturn: number;
  sharpeRatio: number;
  maxDrawdown: number;
  volatility: number;
  beta: number;
  alpha: number;
  informationRatio: number;
  trackingError: number;
}

interface BenchmarkComparison {
  benchmark: string;
  portfolioReturn: number;
  benchmarkReturn: number;
  excessReturn: number;
  hitRate: number;
}

interface Props {
  data?: {
    metrics?: PortfolioFitMetrics;
    benchmark?: BenchmarkComparison;
    fitScore?: number;
    rating?: string;
  } | null;
}

export function PortfolioFitSection({ data }: Props) {
  const [loading, setLoading] = useState(!data);

  useEffect(() => {
    if (data) setLoading(false);
  }, [data]);

  // No invented placeholder metrics: without real data the panel says so (it used to show
  // a Sharpe of 1.34, rating "A-", etc. whenever the payload was missing).
  if (!data?.metrics || !data?.benchmark) {
    return (
      <Card title="Portfolio fit">
        <div className="p-4 text-xs text-text-tertiary font-mono">
          {loading ? 'Loading…' : 'Portfolio fit metrics unavailable — no performance data supplied.'}
        </div>
      </Card>
    );
  }
  const metrics = data.metrics;
  const benchmark = data.benchmark;
  const fitScore = data.fitScore ?? null;
  const rating = data.rating ?? '—';

  const getTrendIcon = (value: number) => {
    if (value > 0) return <TrendingUp className="w-4 h-4 text-green" />;
    if (value < 0) return <TrendingDown className="w-4 h-4 text-red" />;
    return <Minus className="w-4 h-4 text-text-tertiary" />;
  };

  return (
    <section id="portfolio-fit" className="terminal-section">
      <div className="section-header">
        <span className="section-tag">FIT</span>
        <h2 className="section-title">Portfolio Fit</h2>
        <Badge variant={fitScore == null ? 'neutral' : fitScore >= 80 ? 'success' : fitScore >= 60 ? 'warning' : 'danger'} className="ml-2">
          {rating}
        </Badge>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Card className="p-4">
          <h3 className="text-xs text-text-secondary uppercase mb-3">Performance Metrics</h3>
          {loading ? (
            <div className="h-32 animate-pulse bg-surface-2 rounded" />
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Total Return</div>
                <div className="flex items-center gap-1">
                  {getTrendIcon(metrics.totalReturn)}
                  <span className={`text-lg font-mono font-bold ${metrics.totalReturn >= 0 ? 'text-green' : 'text-red'}`}>
                    {metrics.totalReturn > 0 ? '+' : ''}{fixedDp(metrics.totalReturn, 1)}%
                  </span>
                </div>
              </div>
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Sharpe Ratio</div>
                <div className="text-lg font-mono font-bold text-text-primary">
                  {fixedDp(metrics.sharpeRatio, 2)}
                </div>
              </div>
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Max Drawdown</div>
                <div className="text-lg font-mono font-bold text-red">
                  {fixedDp(metrics.maxDrawdown, 1)}%
                </div>
              </div>
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Volatility</div>
                <div className="text-lg font-mono font-bold text-text-primary">
                  {fixedDp(metrics.volatility, 1)}%
                </div>
              </div>
            </div>
          )}
        </Card>

        <Card className="p-4">
          <h3 className="text-xs text-text-secondary uppercase mb-3">Risk Metrics</h3>
          {loading ? (
            <div className="h-32 animate-pulse bg-surface-2 rounded" />
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Beta</div>
                <div className="text-lg font-mono font-bold text-text-primary">
                  {fixedDp(metrics.beta, 2)}
                </div>
              </div>
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Alpha</div>
                <div className={`text-lg font-mono font-bold ${metrics.alpha >= 0 ? 'text-green' : 'text-red'}`}>
                  {metrics.alpha > 0 ? '+' : ''}{fixedDp(metrics.alpha, 1)}%
                </div>
              </div>
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Info Ratio</div>
                <div className="text-lg font-mono font-bold text-text-primary">
                  {fixedDp(metrics.informationRatio, 2)}
                </div>
              </div>
              <div className="p-2 bg-surface-2">
                <div className="text-2xs text-text-tertiary uppercase">Tracking Error</div>
                <div className="text-lg font-mono font-bold text-text-primary">
                  {fixedDp(metrics.trackingError, 1)}%
                </div>
              </div>
            </div>
          )}
        </Card>
      </div>

      <Card className="p-4 mt-4">
        <h3 className="text-xs text-text-secondary uppercase mb-3">Benchmark vs {benchmark.benchmark}</h3>
        {loading ? (
          <div className="h-16 animate-pulse bg-surface-2 rounded" />
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div>
              <div className="text-2xs text-text-tertiary uppercase">Portfolio</div>
              <div className={`text-xl font-mono font-bold ${benchmark.portfolioReturn >= 0 ? 'text-green' : 'text-red'}`}>
                {benchmark.portfolioReturn > 0 ? '+' : ''}{fixedDp(benchmark.portfolioReturn, 1)}%
              </div>
            </div>
            <div>
              <div className="text-2xs text-text-tertiary uppercase">Benchmark</div>
              <div className="text-xl font-mono font-bold text-text-primary">
                {benchmark.benchmarkReturn > 0 ? '+' : ''}{fixedDp(benchmark.benchmarkReturn, 1)}%
              </div>
            </div>
            <div>
              <div className="text-2xs text-text-tertiary uppercase">Excess Return</div>
              <div className={`text-xl font-mono font-bold ${benchmark.excessReturn >= 0 ? 'text-green' : 'text-red'}`}>
                {benchmark.excessReturn > 0 ? '+' : ''}{fixedDp(benchmark.excessReturn, 1)}%
              </div>
            </div>
            <div>
              <div className="text-2xs text-text-tertiary uppercase">Hit Rate</div>
              <div className="text-xl font-mono font-bold text-text-primary">
                {benchmark.hitRate}%
              </div>
            </div>
          </div>
        )}
      </Card>
    </section>
  );
}
