import type { ReactNode } from "react";
import "./globals.css";
export const metadata = {title:"Bitezy Admin",description:"Bitezy administration portal"};
export default function RootLayout({children}:{children:ReactNode}) {
  return <html lang="en"><body>{children}</body></html>;
}
