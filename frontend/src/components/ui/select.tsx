import * as React from 'react'
import { cn } from '@/lib/utils'

export const Select = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, ...props }, ref) => (
    <select ref={ref} className={cn('h-9 w-full rounded-md border border-input bg-card px-2 text-sm disabled:opacity-50', className)} {...props} />
  ),
)
Select.displayName = 'Select'
