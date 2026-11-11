// Why a panel has nothing to show. A plain reason prints as it is; an empty book — the most common reason on the
// Trading desk, where nine panels measure positions — becomes a short explanation with the next step to take, instead
// of a dead end repeated panel after panel.
import { ArrowRight } from 'lucide-react';
import { openPanel } from '@/lib/commands';

const EMPTY_BOOK = /no positions|positions first|no positions or trades|book is empty/i;

export function Unavailable({ reason, fallback, measures, className }: {
  reason?: string | null; fallback: string; measures?: string; className?: string;
}) {
  const text = reason || fallback;
  if (!EMPTY_BOOK.test(text)) {
    return <div className={className ?? 'p-6 bg-surface-1 border border-border text-center text-sm text-text-secondary'}>{text}</div>;
  }
  return (
    <div className="empty-book" role="status">
      <div className="empty-book-title">The book has no positions yet</div>
      <p className="empty-book-text">{measures ? `${measures} is measured on the fund's holdings.` : 'This panel measures the fund\'s holdings.'} Add a position, or
        stage one from a reviewed trade idea, and it fills in.</p>
      <div className="empty-book-actions">
        <button type="button" className="empty-book-primary" onClick={() => openPanel('portfolio-positions')}>Add a position <ArrowRight size={12} aria-hidden /></button>
        <button type="button" className="empty-book-secondary" onClick={() => openPanel('trade-ideas')}>Review trade ideas</button>
      </div>
    </div>
  );
}
