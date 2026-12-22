/**
 * Calculated columns: a small, safe expression language (no `eval`).
 *
 *   PHIE * (1 - SW)                         -> number
 *   log10(PERM)                             -> number
 *   if(VSH < 0.4 and PHIE > 0.1, 'Net', 'Non-net')   -> category
 *   [oil_cum] / 1000 ; year(date) ; month(date)
 *
 * Operators: + - * / ^, comparisons (< <= > >= == !=), and / or / not.
 * Functions: abs sqrt exp ln log10 log(x, base) pow min max clamp round floor ceil if isnan
 * coalesce year month day. Column names are bare identifiers or [in brackets].
 */

import { readable } from './names';
import type { Column } from './types';

/** natural label order: P2 before P10 */
const NATURAL = new Intl.Collator('en', { numeric: true, sensitivity: 'base' });

type Val = number | string;
type Fn = (i: number) => Val;

interface Tok {
  t: 'num' | 'str' | 'id' | 'op' | '(' | ')' | ',' | 'end';
  v: string;
}

function lex(src: string): Tok[] {
  const out: Tok[] = [];
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (/\s/.test(c)) {
      i++;
    } else if (/[0-9.]/.test(c)) {
      const m = /^(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?/.exec(src.slice(i))!;
      out.push({ t: 'num', v: m[0] });
      i += m[0].length;
    } else if (c === "'" || c === '"') {
      const j = src.indexOf(c, i + 1);
      if (j < 0) throw new Error('unclosed string');
      out.push({ t: 'str', v: src.slice(i + 1, j) });
      i = j + 1;
    } else if (c === '[') {
      const j = src.indexOf(']', i);
      if (j < 0) throw new Error('unclosed [column]');
      out.push({ t: 'id', v: src.slice(i + 1, j) });
      i = j + 1;
    } else if (/[A-Za-z_]/.test(c)) {
      const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(src.slice(i))!;
      out.push({ t: 'id', v: m[0] });
      i += m[0].length;
    } else if ('()'.includes(c)) {
      out.push({ t: c as '(' | ')', v: c });
      i++;
    } else if (c === ',') {
      out.push({ t: ',', v: c });
      i++;
    } else {
      const two = src.slice(i, i + 2);
      if (['<=', '>=', '==', '!=', '<>'].includes(two)) {
        out.push({ t: 'op', v: two === '<>' ? '!=' : two });
        i += 2;
      } else if ('+-*/^<>='.includes(c)) {
        out.push({ t: 'op', v: c === '=' ? '==' : c });
        i++;
      } else throw new Error(`unexpected '${c}'`);
    }
  }
  out.push({ t: 'end', v: '' });
  return out;
}

const BIN: Record<string, number> = { or: 1, and: 2, '==': 3, '!=': 3, '<': 4, '<=': 4, '>': 4, '>=': 4, '+': 5, '-': 5, '*': 6, '/': 6, '^': 8 };

const asNum = (v: Val) => (typeof v === 'number' ? v : Number.NaN);
const DAY = 86_400_000;

const FUNCS: Record<string, (a: Val[]) => Val> = {
  abs: ([a]) => Math.abs(asNum(a)),
  sqrt: ([a]) => Math.sqrt(asNum(a)),
  exp: ([a]) => Math.exp(asNum(a)),
  ln: ([a]) => Math.log(asNum(a)),
  log10: ([a]) => Math.log10(asNum(a)),
  log: ([a, b]) => (b === undefined ? Math.log(asNum(a)) : Math.log(asNum(a)) / Math.log(asNum(b))),
  pow: ([a, b]) => Math.pow(asNum(a), asNum(b)),
  min: (a) => Math.min(...a.map(asNum)),
  max: (a) => Math.max(...a.map(asNum)),
  clamp: ([v, lo, hi]) => Math.min(asNum(hi), Math.max(asNum(lo), asNum(v))),
  round: ([a, d]) => {
    const k = Math.pow(10, d === undefined ? 0 : asNum(d));
    return Math.round(asNum(a) * k) / k;
  },
  floor: ([a]) => Math.floor(asNum(a)),
  ceil: ([a]) => Math.ceil(asNum(a)),
  isnan: ([a]) => (typeof a === 'number' && Number.isNaN(a) ? 1 : a === '' ? 1 : 0),
  coalesce: (a) => a.find((v) => (typeof v === 'number' ? !Number.isNaN(v) : v !== '')) ?? Number.NaN,
  year: ([a]) => new Date(asNum(a)).getUTCFullYear(),
  month: ([a]) => new Date(asNum(a)).getUTCMonth() + 1,
  day: ([a]) => Math.floor(asNum(a) / DAY),
};

export interface Compiled {
  /** column names the expression reads */
  deps: string[];
  /** evaluate over n rows with the given columns -> a column (num, or cat when it yields text) */
  run(cols: Map<string, Column>, n: number, name: string): Column;
}

export function compile(src: string): Compiled {
  const toks = lex(src);
  let p = 0;
  const deps = new Set<string>();
  // the parser builds closures over a column lookup bound at run time
  type Node = (env: Env) => Fn;
  interface Env {
    col(name: string): Column;
  }
  const peek = () => toks[p];
  const take = () => toks[p++];
  function expect(t: Tok['t']) {
    const k = take();
    if (k.t !== t) throw new Error(`expected ${t === 'end' ? 'end of expression' : `'${t}'`} near '${k.v}'`);
    return k;
  }
  function primary(): Node {
    const k = take();
    if (k.t === 'num') {
      const v = Number(k.v);
      return () => () => v;
    }
    if (k.t === 'str') {
      const v = k.v;
      return () => () => v;
    }
    if (k.t === '(') {
      const e = expr(0);
      expect(')');
      return e;
    }
    if (k.t === 'op' && k.v === '-') {
      const e = unary();
      return (env) => {
        const f = e(env);
        return (i) => -asNum(f(i));
      };
    }
    if (k.t === 'id') {
      const lower = k.v.toLowerCase();
      if (lower === 'not') {
        const e = unary();
        return (env) => {
          const f = e(env);
          return (i) => (asNum(f(i)) ? 0 : 1);
        };
      }
      if (peek().t === '(' && (lower in FUNCS || lower === 'if')) {
        take();
        const args: Node[] = [];
        if (peek().t !== ')') {
          args.push(expr(0));
          while (peek().t === ',') {
            take();
            args.push(expr(0));
          }
        }
        expect(')');
        if (lower === 'if') {
          if (args.length !== 3) throw new Error('if(condition, then, else) takes 3 arguments');
          return (env) => {
            const [c, a, b] = args.map((n) => n(env));
            return (i) => {
              const v = c(i);
              return typeof v === 'number' && v && !Number.isNaN(v) ? a(i) : b(i);
            };
          };
        }
        const fn = FUNCS[lower];
        return (env) => {
          const fs = args.map((n) => n(env));
          return (i) => fn(fs.map((f) => f(i)));
        };
      }
      if (lower === 'true' || lower === 'false') {
        const v = lower === 'true' ? 1 : 0;
        return () => () => v;
      }
      const name = k.v;
      deps.add(name);
      return (env) => {
        const c = env.col(name);
        const d = c.data;
        if (c.kind === 'cat') {
          const labels = c.labels ?? [];
          return (i) => (d[i] >= 0 ? labels[d[i]] : '');
        }
        return (i) => d[i];
      };
    }
    throw new Error(k.t === 'end' ? 'unexpected end of expression' : `unexpected '${k.v}'`);
  }
  function unary(): Node {
    return primary();
  }
  function expr(minPrec: number): Node {
    let left = unary();
    for (;;) {
      const k = peek();
      const op = k.t === 'op' ? k.v : k.t === 'id' && ['and', 'or'].includes(k.v.toLowerCase()) ? k.v.toLowerCase() : null;
      if (!op || BIN[op] === undefined || BIN[op] < minPrec) return left;
      take();
      const right = expr(op === '^' ? BIN[op] : BIN[op] + 1);
      const l = left;
      left = (env) => {
        const a = l(env);
        const b = right(env);
        switch (op) {
          case '+':
            return (i) => {
              const x = a(i), y = b(i);
              return typeof x === 'string' || typeof y === 'string' ? `${x}${y}` : x + y;
            };
          case '-':
            return (i) => asNum(a(i)) - asNum(b(i));
          case '*':
            return (i) => asNum(a(i)) * asNum(b(i));
          case '/':
            return (i) => asNum(a(i)) / asNum(b(i));
          case '^':
            return (i) => Math.pow(asNum(a(i)), asNum(b(i)));
          case '==':
            return (i) => (a(i) === b(i) ? 1 : 0);
          case '!=':
            return (i) => (a(i) !== b(i) ? 1 : 0);
          case '<':
            return (i) => (a(i) < b(i) ? 1 : 0);
          case '<=':
            return (i) => (a(i) <= b(i) ? 1 : 0);
          case '>':
            return (i) => (a(i) > b(i) ? 1 : 0);
          case '>=':
            return (i) => (a(i) >= b(i) ? 1 : 0);
          case 'and':
            return (i) => (asNum(a(i)) && asNum(b(i)) ? 1 : 0);
          default:
            return (i) => (asNum(a(i)) || asNum(b(i)) ? 1 : 0);
        }
      };
    }
  }
  const root = expr(0);
  expect('end');
  return {
    deps: [...deps],
    run(cols, n, name) {
      const env = {
        col(c: string) {
          const hit = cols.get(c);
          if (!hit) throw new Error(`no column '${c}'`);
          return hit;
        },
      };
      const f = root(env);
      const first = n ? f(0) : 0;
      let isText = typeof first === 'string';
      const vals: Val[] = new Array(n);
      for (let i = 0; i < n; i++) {
        const v = f(i);
        vals[i] = v;
        if (typeof v === 'string') isText = true;
      }
      if (isText) {
        const labels: string[] = [];
        const index = new Map<string, number>();
        const codes = new Int32Array(n);
        for (let i = 0; i < n; i++) {
          const s = typeof vals[i] === 'number' ? (Number.isNaN(vals[i]) ? '' : String(vals[i])) : (vals[i] as string);
          if (s === '') {
            codes[i] = -1;
            continue;
          }
          let k = index.get(s);
          if (k === undefined) {
            k = labels.length;
            labels.push(s);
            index.set(s, k);
          }
          codes[i] = k;
        }
        // labels in natural order (P2 before P10, 'high' / 'low' alphabetically), not in order of appearance
        const order = labels.map((_, k) => k).sort((a, b) => NATURAL.compare(labels[a], labels[b]));
        const remap = new Int32Array(labels.length);
        order.forEach((k, i) => (remap[k] = i));
        for (let i = 0; i < n; i++) if (codes[i] >= 0) codes[i] = remap[codes[i]];
        const sorted = order.map((k) => labels[k]);
        return { name, title: readable(name), kind: 'cat', unit: null, data: codes, labels: sorted, min: 0, max: sorted.length - 1 };
      }
      const data = new Float64Array(n);
      let lo = Infinity, hi = -Infinity;
      for (let i = 0; i < n; i++) {
        const v = asNum(vals[i]);
        data[i] = v;
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
      return { name, title: readable(name), kind: 'num', unit: null, data, labels: null, min: lo, max: hi };
    },
  };
}
