// ESLint Configuration — Phase 4E
// Enforces format library usage and code quality rules

module.exports = {
  root: true,
  env: { browser: true, es2020: true },
  extends: [
    'eslint:recommended',
    'plugin:@typescript-eslint/recommended',
    'plugin:react-hooks/recommended',
  ],
  ignorePatterns: ['dist', '.eslintrc.cjs', 'vite.config.ts', 'src/types/api-generated.ts'],
  parser: '@typescript-eslint/parser',
  // Type-aware rules (prefer-optional-chain / prefer-nullish-coalescing) need the TS project.
  // tsconfig.eslint.json, not tsconfig.json: the latter excludes the test files, so pointing
  // at it made ESLint fail to parse all 82 of them and lint none.
  parserOptions: { project: ['./tsconfig.eslint.json'], tsconfigRootDir: __dirname },
  plugins: ['react-refresh'],
  rules: {
    'react-refresh/only-export-components': [
      'warn',
      { allowConstantExport: true },
    ],
    // Custom rule: prefer format library over toFixed
    'no-restricted-syntax': [
      'error',
      {
        selector: 'CallExpression[callee.property.name="toFixed"]',
        message: 'Use format library (fmtPrice, fmtChange, fmtRate) instead of toFixed()',
      },
    ],
    // Enforce no direct number formatting
    'no-restricted-properties': [
      'error',
      {
        object: 'Number',
        property: 'toFixed',
        message: 'Use format library instead',
      },
      {
        object: 'Number',
        property: 'toPrecision',
        message: 'Use format library instead',
      },
    ],
    // TypeScript specific rules
    '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_', ignoreRestSiblings: true }],
    '@typescript-eslint/no-explicit-any': 'error',
    '@typescript-eslint/prefer-optional-chain': 'error',
    // `x || d` and `x ?? d` differ for 0 / '' / false; only objects (where they can't) must use ??.
    '@typescript-eslint/prefer-nullish-coalescing': ['error', { ignorePrimitives: { string: true, number: true, boolean: true, bigint: true } }],
    // Import organization
    'sort-imports': [
      'error',
      {
        ignoreDeclarationSort: true,
        memberSyntaxSortOrder: ['none', 'all', 'multiple', 'single'],
      },
    ],
    // React hooks
    'react-hooks/rules-of-hooks': 'error',
    'react-hooks/exhaustive-deps': 'warn',
    // General code quality
    'eqeqeq': ['error', 'always', { null: 'ignore' }],  // `x == null` is the idiomatic null-or-undefined test
    'no-console': ['warn', { allow: ['warn', 'error'] }],
    'prefer-const': 'error',
    'no-var': 'error',
  },
  overrides: [
    {
      // The format library is where toFixed() is meant to live.
      files: ['src/lib/format.ts', 'src/utils/format.ts'],
      rules: { 'no-restricted-syntax': 'off' },
    },
    {
      files: ['**/*.test.ts', '**/*.test.tsx'],
      rules: {
        'no-console': 'off',
        'no-restricted-syntax': 'off',   // tests build expected strings with toFixed()
      },
    },
  ],
};
