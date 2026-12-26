import './globals.css'
import type { Metadata } from 'next'
export const metadata: Metadata = { title: 'StudentFlex AI', description: 'Flexible student work around your studies' }
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) { return <html lang="en"><body>{children}</body></html> }
