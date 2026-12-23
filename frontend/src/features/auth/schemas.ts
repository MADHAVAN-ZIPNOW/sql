import { z } from 'zod'

// Mirrors backend rules (min 10 chars, upper + lower + digit). The backend remains authoritative.
export const passwordSchema = z
  .string()
  .min(10, 'Use at least 10 characters')
  .max(128, 'Use at most 128 characters')
  .regex(/[a-z]/, 'Include a lower-case letter')
  .regex(/[A-Z]/, 'Include an upper-case letter')
  .regex(/\d/, 'Include a digit')

export const loginSchema = z.object({
  email: z.string().min(1, 'Email is required').email('Enter a valid email'),
  password: z.string().min(1, 'Password is required'),
  mfa_code: z.string().optional(),
})

export const registerSchema = z.object({
  full_name: z.string().trim().min(1, 'Name is required').max(200),
  email: z.string().min(1, 'Email is required').email('Enter a valid email'),
  organization_name: z.string().trim().max(200).optional(),
  password: passwordSchema,
})

export const forgotSchema = z.object({ email: z.string().min(1, 'Email is required').email('Enter a valid email') })
export const resetSchema = z.object({ password: passwordSchema })

export type LoginInput = z.infer<typeof loginSchema>
export type RegisterInput = z.infer<typeof registerSchema>
