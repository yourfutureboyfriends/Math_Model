// Diagnostic logging that only prints in development builds (connection and fetch chatter stays out of production consoles).
export const devLog = (...args: unknown[]): void => {
  // eslint-disable-next-line no-console
  if (import.meta.env.DEV) console.debug(...args);
};
