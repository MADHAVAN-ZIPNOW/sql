import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'

// Slow machines / parallel runs: the default 1 s is too tight for lazy-loaded pages, and a real failure still fails (just later).
configure({ asyncUtilTimeout: 5000 })

afterEach(() => cleanup())
