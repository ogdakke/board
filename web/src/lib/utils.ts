import { clsx, type ClassValue } from "clsx"
// Board's shadcn variants have fixed, non-conflicting utility classes.
// Avoid shipping a runtime Tailwind class conflict resolver for these primitives.
export function cn(...inputs: ClassValue[]) { return clsx(inputs) }
