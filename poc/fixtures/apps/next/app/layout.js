export const metadata = { title: 'Fieldnotes (Next.js)' };

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <head>
        <script src="/shared/p0-probe.js" />
        <link rel="stylesheet" href="/shared/fonts.css" />
        <link rel="stylesheet" href="/shared/site.css" />
        <link rel="stylesheet" href="/next-app.css" />
      </head>
      <body>
        <header className="site"><span className="brand">Fieldnotes</span>
          <nav aria-label="Main"><a href="/n01">Releases</a><a href="/n02">Incidents</a></nav></header>
        <main>{children}</main>
      </body>
    </html>
  );
}
