'use client'

import { createContext, useContext, useEffect, useState } from 'react'
import { fetchBackendSettings, updateBackendSettings } from '@/lib/db-api'
import { useAuth } from '@/contexts/auth-context'

type Theme = 'dark' | 'light'

interface ThemeContextType {
  theme: Theme
  isDarkMode: boolean
  toggleTheme: () => void
  setTheme: (theme: Theme) => void
}

const ThemeContext = createContext<ThemeContextType | undefined>(undefined)

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const { user, isAuthenticated } = useAuth()
  const [theme, setThemeState] = useState<Theme>('dark')

  const applyThemeClass = (newTheme: Theme) => {
    const html = document.documentElement
    html.classList.toggle('dark', newTheme === 'dark')
    html.classList.toggle('light', newTheme === 'light')
  }

  useEffect(() => {
    async function loadSettings() {
      if (isAuthenticated && user) {
        const settings = await fetchBackendSettings(String(user.id))
        const initialTheme: Theme = settings.dark_mode ? 'dark' : 'light'
        setThemeState(initialTheme)
        applyThemeClass(initialTheme)
        return
      }
      const saved = typeof window !== 'undefined' ? localStorage.getItem('ux_theme') : null
      const initialTheme: Theme = saved === 'light' ? 'light' : 'dark'
      setThemeState(initialTheme)
      applyThemeClass(initialTheme)
    }
    loadSettings()
  }, [isAuthenticated, user])

  const setTheme = (newTheme: Theme) => {
    const isDark = newTheme === 'dark'
    setThemeState(newTheme)
    applyThemeClass(newTheme)
    if (typeof window !== 'undefined') {
      localStorage.setItem('ux_theme', newTheme)
    }
    if (isAuthenticated && user) {
      updateBackendSettings(String(user.id), { dark_mode: isDark })
    }
  }

  const toggleTheme = () => {
    const nextTheme = theme === 'dark' ? 'light' : 'dark'
    setTheme(nextTheme)
  }

  const isDarkMode = theme === 'dark'

  return (
    <ThemeContext.Provider value={{ theme, isDarkMode, toggleTheme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  const context = useContext(ThemeContext)
  if (context === undefined) {
    throw new Error('useTheme must be used within a ThemeProvider')
  }
  return context
}
