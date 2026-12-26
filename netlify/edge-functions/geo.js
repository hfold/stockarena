// PAESE DEL VISITATORE (17/12) per la lingua del sito: scrive solo il codice del paese (es. IT) nel cookie sa-geo,
// che web/i18n.js legge per scegliere italiano o inglese quando il visitatore non ha ancora scelto. Nessun altro dato.
export default async (req, context) => {
  const c = context.geo && context.geo.country && context.geo.country.code;
  if (c && !context.cookies.get("sa-geo")) {
    context.cookies.set({ name: "sa-geo", value: c, path: "/", sameSite: "Lax",
                          expires: new Date(Date.now() + 30 * 86400e3) });
  }
  return context.next();
};

// solo le pagine: dati, prezzi, font e script non passano di qui
export const config = {
  path: "/*",
  excludedPath: ["/*.json", "/*.js", "/*.css", "/*.png", "/*.ico", "/*.svg", "/*.woff2", "/*.gz",
                 "/fonts/*", "/prices/*", "/criteria/*"],
};
