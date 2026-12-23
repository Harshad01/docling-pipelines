import type React from 'react';

interface DefinitionItemProps {
  readonly term: string;
  readonly children: React.ReactNode;
  readonly className?: string;
  readonly termClassName?: string;
  readonly valueClassName?: string;
}

export function DefinitionItem({
  term,
  children,
  className,
  termClassName,
  valueClassName,
}: DefinitionItemProps): React.JSX.Element {
  return (
    <div className={className}>
      <dt className={termClassName}>{term}</dt>
      <dd className={valueClassName}>{children}</dd>
    </div>
  );
}
