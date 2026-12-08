export interface SpreadReview {
  symbol: string;
  expiry: string;
  valuationTime: string;
  legs: { contract: string; side: number; qty: number; premium: number }[];
  debit: number;
  breakevens: number[];
}

const reviews = new Map<string, SpreadReview>();
export function recordSpreadReview(scope: string, review: SpreadReview) {
  reviews.set(scope, review);
}
export function spreadReview(scope: string) {
  return reviews.get(scope);
}
