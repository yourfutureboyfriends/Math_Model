import { useEffect, useRef, useState } from 'react';


/** Flash class for a value that changed since the last render ('flash-up' / 'flash-down' for 1.2 s). */

export function useTickFlash(value: number | null | undefined): string {
  const prev = useRef(value);
  const [flash, setFlash] = useState('');
  useEffect(() => {
    if (value != null && prev.current != null && value !== prev.current) {
      setFlash(value > prev.current ? 'flash-up' : 'flash-down');
      prev.current = value;
      const t = setTimeout(() => setFlash(''), 1200);
      return () => clearTimeout(t);
    }
    prev.current = value;
  }, [value]);
  return flash;
}
