/* Macro Terminal custom functions for Excel. Each function calls the platform's read-only Excel API through the
   add-in's own server (same origin, /api/xl/v1/...) with the key saved from the task pane. Errors come back as Excel
   errors carrying the platform's message. Plain script (no bundler); `module.exports` is only for the unit tests. */
'use strict';

var KEY_NAME = 'mt_api_key';
var EXCEL_EPOCH = Date.UTC(1899, 11, 30);

/* An Excel date serial (45000) or text ('2025-01-02') as YYYY-MM-DD; '' when empty. */
function toIsoDate(v) {
  if (v === null || v === undefined || v === '') return '';
  if (typeof v === 'number' && isFinite(v)) return new Date(EXCEL_EPOCH + Math.round(v) * 86400000).toISOString().slice(0, 10);
  var s = String(v).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  throw new Error('Dates are YYYY-MM-DD or Excel dates, not "' + s + '"');
}

/* Symbols from text ("AAPL, msft") or a range ([["AAPL"],["MSFT"]]) as a comma list. */
function toSymbols(v) {
  var flat = [];
  (Array.isArray(v) ? v : [[v]]).forEach(function (row) { (Array.isArray(row) ? row : [row]).forEach(function (c) { flat.push(c); }); });
  var out = [];
  flat.forEach(function (c) { String(c === null || c === undefined ? '' : c).split(/[,;\s]+/).forEach(function (s) { if (s) out.push(s.toUpperCase()); }); });
  if (!out.length) throw new Error('Give at least one symbol');
  return out.join(',');
}

/* Excel cells can't hold null: blanks become empty strings; numbers and text pass through. */
function toCells(values, headers) {
  var rows = (values || []).map(function (r) { return r.map(function (c) { return c === null || c === undefined ? '' : c; }); });
  return headers === false ? rows.slice(1) : rows;
}

function query(params) {
  return Object.keys(params).filter(function (k) { return params[k] !== '' && params[k] !== undefined && params[k] !== null; })
    .map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(params[k]); }).join('&');
}

function getKey() {
  if (typeof OfficeRuntime !== 'undefined' && OfficeRuntime.storage) return OfficeRuntime.storage.getItem(KEY_NAME);
  return Promise.resolve(typeof localStorage !== 'undefined' ? localStorage.getItem(KEY_NAME) : null);
}

function call(path, params, fetchImpl) {
  var f = fetchImpl || fetch;
  return getKey().then(function (key) {
    if (!key) throw new Error('Not connected: open Home › Macro Terminal › Connect and paste your API key');
    return f('/api/xl/v1/' + path + '?' + query(params), { headers: { 'X-MT-Key': key } });
  }).then(function (r) {
    return r.json().catch(function () { return {}; }).then(function (j) {
      if (!r.ok) throw new Error((j && j.detail) || ('HTTP ' + r.status));
      return j;
    });
  });
}

function fail(e) {
  if (typeof CustomFunctions !== 'undefined') throw new CustomFunctions.Error(CustomFunctions.ErrorCode.notAvailable, String(e && e.message || e).slice(0, 200));
  throw e;
}

function FIELD(symbols, fields, headers) {
  return call('field', { symbols: toSymbols(symbols), fields: fields || 'price' }).then(function (j) { return toCells(j.values, headers); }).catch(fail);
}
function PRICE(symbol) {
  return call('field', { symbols: toSymbols(symbol), fields: 'price' }).then(function (j) {
    var v = j.values && j.values[1] && j.values[1][1];
    if (typeof v !== 'number') throw new Error('No price for ' + symbol);
    return v;
  }).catch(fail);
}
function HISTORY(symbol, start, end, fields, interval) {
  return call('history', { symbol: String(symbol).trim().toUpperCase(), start: toIsoDate(start), end: toIsoDate(end), fields: fields || 'close', interval: interval || '1d' })
    .then(function (j) { return toCells(j.values); }).catch(fail);
}
function SERIES(id, start) {
  return call('series', { id: String(id).trim().toUpperCase(), start: toIsoDate(start) }).then(function (j) { return toCells(j.values); }).catch(fail);
}
function POSITIONS() { return call('positions', {}).then(function (j) { return toCells(j.values); }).catch(fail); }
function PNL() { return call('pnl', {}).then(function (j) { return toCells(j.values); }).catch(fail); }
function RISK() { return call('risk', {}).then(function (j) { return toCells(j.values); }).catch(fail); }
function BASKET(id, period) { return call('basket', { id: id, period: period || '1y' }).then(function (j) { return toCells(j.values); }).catch(fail); }

if (typeof CustomFunctions !== 'undefined') {
  CustomFunctions.associate('FIELD', FIELD); CustomFunctions.associate('PRICE', PRICE); CustomFunctions.associate('HISTORY', HISTORY);
  CustomFunctions.associate('SERIES', SERIES); CustomFunctions.associate('POSITIONS', POSITIONS); CustomFunctions.associate('PNL', PNL);
  CustomFunctions.associate('RISK', RISK); CustomFunctions.associate('BASKET', BASKET);
}
if (typeof module !== 'undefined') module.exports = { toIsoDate: toIsoDate, toSymbols: toSymbols, toCells: toCells, query: query, call: call, KEY_NAME: KEY_NAME };
