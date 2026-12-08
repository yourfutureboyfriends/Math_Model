import { expect, it } from 'vitest';
import { toCsv } from './csv';

it('preserves numeric costs, missing values and literal external identifiers', () => {
  const csv = toCsv(['id', 'fee', 'tax'], [['=external()', -1.5, null], ['A,"B"', 0, 0]]);
  expect(csv).toBe("id,fee,tax\n'=external(),-1.5,\n\"A,\"\"B\"\"\",0,0\n");
});
