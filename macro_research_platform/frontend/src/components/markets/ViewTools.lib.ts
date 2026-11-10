import { useContentDensity } from '@/lib/contentDensity';
import { useState } from 'react';


export function useMarketDisplay() {
  const { density, setDensity } = useContentDensity();
  const [focused, setFocused] = useState(false);
  return { density, setDensity, focused, setFocused };
}
