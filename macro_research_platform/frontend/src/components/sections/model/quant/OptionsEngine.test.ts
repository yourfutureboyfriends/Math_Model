import { describe, expect, it } from 'vitest';
import { rawField } from './OptionsEngine.lib';

describe('rawField', () => {
  it('returns the exact text of a nested object, keeping 1.0 as written', () => {
    const text = '{"strategies":["a"],"defaults":{"config_id":"x","config":{"n":1.0,"s":"a}\\"b","l":[1.50,{"k":2.0}]}},"tail":1}';
    expect(rawField(text, 'defaults')).toBe('{"config_id":"x","config":{"n":1.0,"s":"a}\\"b","l":[1.50,{"k":2.0}]}}');
  });
  it('returns null for a missing key or a scalar', () => {
    expect(rawField('{"a":1}', 'b')).toBeNull();
    expect(rawField('{"a":1}', 'a')).toBeNull();
  });
});
