import { describe, expect, it } from 'vitest'
import { loginSchema, passwordSchema, registerSchema } from './schemas'

describe('passwordSchema', () => {
  it.each(['short1A', 'alllowercase123', 'ALLUPPERCASE123', 'NoDigitsHereAtAll'])('rejects %s', (pw) => {
    expect(passwordSchema.safeParse(pw).success).toBe(false)
  })
  it('accepts a strong password', () => expect(passwordSchema.safeParse('Str0ngPassw0rd!').success).toBe(true))
})

describe('loginSchema / registerSchema', () => {
  it('requires email and password', () => {
    const r = loginSchema.safeParse({ email: '', password: '' })
    expect(r.success).toBe(false)
  })
  it('rejects invalid email', () => expect(loginSchema.safeParse({ email: 'nope', password: 'x' }).success).toBe(false))
  it('validates registration', () => {
    expect(registerSchema.safeParse({ full_name: 'A', email: 'a@b.co', password: 'Str0ngPassw0rd!' }).success).toBe(true)
    expect(registerSchema.safeParse({ full_name: ' ', email: 'a@b.co', password: 'Str0ngPassw0rd!' }).success).toBe(false)
  })
})
