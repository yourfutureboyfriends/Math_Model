import {expect, it} from 'vitest';
import {fromIpynb, toIpynb} from './notebook.lib';

it('round-trips cells through a Jupyter notebook file', () => {
  const cells = ['qb = QuantBook()\nspy = qb.add_equity("SPY").symbol', 'h = qb.history(spy, 20)\n', 'x'];
  const file = toIpynb(cells, 'Study');
  const nb = JSON.parse(file);
  expect(nb.nbformat).toBe(4);
  expect(nb.cells[0].source).toEqual(['qb = QuantBook()\n', 'spy = qb.add_equity("SPY").symbol']);
  expect(nb.cells.every((c: {outputs: unknown[]}) => c.outputs.length === 0)).toBe(true);
  expect(fromIpynb(file)).toEqual({cells, name: 'Study', commented: 0});
});

it('imports QuantConnect research notebooks: magics commented out, Markdown kept as comments, empty cells dropped', () => {
  const file = JSON.stringify({nbformat: 4, metadata: {}, cells: [
    {cell_type: 'markdown', source: ['# Momentum\n', '\n', 'Notes']},
    {cell_type: 'code', source: '%matplotlib inline\nqb = QuantBook()\n  !pip install x'},
    {cell_type: 'code', source: []},
    {cell_type: 'raw', source: 'ignored'},
  ]});
  expect(fromIpynb(file)).toEqual({cells: ['# # Momentum\n#\n# Notes', '# %matplotlib inline\nqb = QuantBook()\n  # !pip install x'], name: null, commented: 2});
  expect(() => fromIpynb('nope')).toThrow(/not JSON/);
  expect(() => fromIpynb('{"a":1}')).toThrow(/no cells/);
  expect(() => fromIpynb('{"cells":[{"cell_type":"code","source":"  "}]}')).toThrow(/no code or Markdown/);
});
