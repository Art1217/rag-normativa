import type { Metadata } from "next";
import { Bungee, Figtree, Space_Mono } from "next/font/google";
import { Header } from "@/components/Header";
import "./globals.css";

const bungee = Bungee({ variable: "--font-bungee", weight: "400", subsets: ["latin"] });
const figtree = Figtree({ variable: "--font-figtree", subsets: ["latin"] });
const spaceMono = Space_Mono({
  variable: "--font-space-mono",
  weight: ["400", "700"],
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Normativa Pyme · La ley, clarita y con su boleta",
  description:
    "Pregunta sobre normativa laboral y tributaria peruana y recibe la respuesta citando el artículo exacto.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="es"
      className={`${bungee.variable} ${figtree.variable} ${spaceMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col font-sans">
        <Header />
        <main className="flex flex-1 flex-col">{children}</main>
        <footer className="mt-auto border-t-[3px] border-ink">
          <div className="mx-auto flex max-w-7xl flex-wrap justify-between gap-3 px-4 py-5 text-sm text-muted sm:px-8">
            <span>
              Información referencial basada en el texto de las normas. No reemplaza la asesoría
              legal.
            </span>
            <span>Hecho en Perú · Textos de El Peruano y SUNAT</span>
          </div>
          <div aria-hidden="true" className="manta h-[14px]" />
        </footer>
      </body>
    </html>
  );
}
