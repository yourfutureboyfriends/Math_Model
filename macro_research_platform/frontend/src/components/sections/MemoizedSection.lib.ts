// Custom comparison function for sections with complex data

export function createSectionComparator<T>(
  propsToCompare: (keyof T)[]
): (prevProps: T, nextProps: T) => boolean {
  return (prevProps, nextProps) => {
    return propsToCompare.every(key => prevProps[key] === nextProps[key]);
  };
}
