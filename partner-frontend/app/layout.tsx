import "@fontsource/inter/latin-400.css";
import "@fontsource/inter/latin-600.css";
import "@fontsource-variable/anek-latin";
import "./style.css";

export const metadata = { title: "Bitezy • Delivery partner" };

export default function Layout({children}: {children: React.ReactNode}) {
  return <html lang="en"><body>{children}</body></html>;
}
