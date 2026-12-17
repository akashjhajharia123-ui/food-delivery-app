import type { Metadata } from 'next';
import '@fontsource/inter/latin-400.css';
import '@fontsource/inter/latin-500.css';
import '@fontsource/inter/latin-600.css';
import '@fontsource-variable/anek-latin/standard.css';
import './globals.css';

export const metadata: Metadata = {
  title: 'Bitezy: food delivery',
  description: 'Sign in to Bitezy with your mobile number or email, or explore meals as a guest.',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en-IN"><body>{children}</body></html>;
}
